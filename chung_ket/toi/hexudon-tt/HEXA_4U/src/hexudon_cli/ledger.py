"""Transactional local receipt ledger for HEXUDON CLI mutations."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .contracts import canonical_url, digest, sanitize
from .errors import CliError


_SCHEMA_VERSION = "1"
_VALID_KINDS = {"submit", "types", "practice_reset"}
_VALID_OUTCOMES = {"not_sent", "accepted", "rejected", "unknown"}
_UNRESOLVED = {"dispatch_possible", "unknown"}


def _utcnow():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _default_state_dir():
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            return Path(local) / "hexudon" / "state"
    xdg = os.environ.get("XDG_STATE_HOME")
    if xdg:
        return Path(xdg) / "hexudon"
    return Path.home() / ".local" / "state" / "hexudon"


def _json_dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _clean_json(value, *, limit=16 * 1024 * 1024):
    try:
        clean = sanitize(value)
        encoded = _json_dump(clean)
    except (TypeError, ValueError) as exc:
        raise CliError("INVALID_RECEIPT_DATA", "Receipt data is not valid JSON", 8) from exc
    if len(encoded.encode("utf-8")) > limit:
        raise CliError("RECEIPT_DATA_TOO_LARGE", "Receipt data exceeds the local size limit", 8)
    return encoded


def _principal_from_context(context):
    """Read only an explicitly verified identity supplied by an adapter."""
    principal = context.get("verified_principal")
    if isinstance(principal, dict):
        if principal.get("verified") is True:
            principal = principal.get("id")
        else:
            principal = None
    if principal is not None:
        if not isinstance(principal, str) or not principal.strip():
            raise CliError("INVALID_CONTEXT", "Verified principal must be a non-empty string", 2)
        return principal.strip()
    return None


def _uuid_value(value, *, field):
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise CliError("INVALID_RECEIPT_ID", f"{field} must be a UUID", 2) from exc


def _parse_ack_ids(ack_ids):
    if ack_ids is None:
        return []
    if not isinstance(ack_ids, (list, tuple)):
        raise CliError("INVALID_ACK_IDS", "Acknowledgement IDs must be supplied as one list", 2)
    values = [_uuid_value(value, field="Acknowledgement ID") for value in ack_ids]
    if len(values) != len(set(values)):
        raise CliError("INVALID_ACK_IDS", "Acknowledgement IDs must not contain duplicates", 2)
    return sorted(values)


class Ledger:
    """SQLite-backed journal. `state_dir` is intended for tests only."""

    def __init__(self, state_dir=None):
        self.state_dir = Path(state_dir) if state_dir is not None else _default_state_dir()
        self.db_path = self.state_dir / "ledger.sqlite3"

    def _corrupt(self, cause=None):
        raise CliError("JOURNAL_CORRUPT", "The local receipt journal is unreadable; mutations are blocked", 8) from cause

    def _connect(self, *, create=False):
        exists = self.db_path.exists()
        if not exists and not create:
            return None
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            if exists and self.db_path.stat().st_size == 0:
                self._corrupt()
            db = sqlite3.connect(str(self.db_path), timeout=5.0, isolation_level=None)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA busy_timeout=5000")
            if not exists:
                mode = db.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
                if str(mode).lower() != "delete":
                    db.close()
                    self._corrupt()
                db.execute("PRAGMA synchronous=EXTRA")
                self._create_schema(db)
                self._check_pragmas(db)
            else:
                self._check_existing_schema(db)
                # synchronous is connection-local in SQLite, so set and verify
                # EXTRA for every new handle rather than assuming it persisted.
                db.execute("PRAGMA synchronous=EXTRA")
                self._check_pragmas(db)
            return db
        except CliError:
            raise
        except (sqlite3.DatabaseError, OSError) as exc:
            self._corrupt(exc)

    def _check_pragmas(self, db):
        try:
            mode = str(db.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            synchronous = int(db.execute("PRAGMA synchronous").fetchone()[0])
            if mode != "delete" or synchronous != 3:
                self._corrupt()
        except (sqlite3.DatabaseError, TypeError, ValueError) as exc:
            self._corrupt(exc)

    def _create_schema(self, db):
        statements = [
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
            "CREATE TABLE operations ("
            "id TEXT PRIMARY KEY, operation_kind TEXT NOT NULL, status TEXT NOT NULL, "
            "created_at TEXT NOT NULL, finished_at TEXT, service TEXT NOT NULL, game_id TEXT NOT NULL, "
            "mode TEXT NOT NULL, auth_ref TEXT NOT NULL, principal_id TEXT, epoch TEXT NOT NULL, "
            "api_day INTEGER, payload_sha256 TEXT NOT NULL, payload_json TEXT, request_path TEXT, "
            "response_json TEXT, error_json TEXT, dispatch_count INTEGER NOT NULL DEFAULT 0)",
            "CREATE INDEX operations_scope ON operations(service, game_id, auth_ref, operation_kind, api_day)",
            "CREATE INDEX operations_principal ON operations(service, game_id, principal_id, operation_kind, api_day)",
            "CREATE TABLE operation_links (child_id TEXT NOT NULL REFERENCES operations(id), "
            "parent_id TEXT NOT NULL REFERENCES operations(id), relation TEXT NOT NULL, "
            "PRIMARY KEY(child_id,parent_id,relation))",
            "CREATE INDEX operation_links_parent ON operation_links(parent_id, relation)",
            "CREATE TABLE principal_bindings (auth_ref TEXT PRIMARY KEY, principal_id TEXT NOT NULL, "
            "provenance TEXT NOT NULL, bound_at TEXT NOT NULL)",
            "CREATE INDEX principal_bindings_principal ON principal_bindings(principal_id)",
            "CREATE TABLE runs (service TEXT NOT NULL, game_id TEXT NOT NULL, auth_ref TEXT NOT NULL, "
            "epoch TEXT NOT NULL, active INTEGER NOT NULL, created_at TEXT NOT NULL, closed_at TEXT, "
            "close_reason TEXT, reset_operation_id TEXT, PRIMARY KEY(service,game_id,auth_ref,epoch))",
            "CREATE INDEX runs_active ON runs(service,game_id,auth_ref,active)",
            "CREATE TABLE local_acknowledgements (id TEXT NOT NULL REFERENCES operations(id), "
            "service TEXT NOT NULL, game_id TEXT NOT NULL, auth_ref TEXT NOT NULL, principal_id TEXT, "
            "reason TEXT NOT NULL, created_at TEXT NOT NULL, consumed_by TEXT, consumed_at TEXT, "
            "PRIMARY KEY(id,service,game_id,auth_ref))",
            "CREATE TABLE run_events (epoch TEXT NOT NULL, service TEXT NOT NULL, game_id TEXT NOT NULL, "
            "auth_ref TEXT NOT NULL, event_type TEXT NOT NULL, reason TEXT NOT NULL, receipt_ids_json TEXT NOT NULL, "
            "created_at TEXT NOT NULL, PRIMARY KEY(epoch,auth_ref))",
            "INSERT INTO meta(key,value) VALUES('schema_version','1')",
        ]
        try:
            db.execute("BEGIN IMMEDIATE")
            for statement in statements:
                db.execute(statement)
            db.execute("COMMIT")
        except sqlite3.DatabaseError as exc:
            try:
                db.execute("ROLLBACK")
            except sqlite3.DatabaseError:
                pass
            self._corrupt(exc)

    def _check_existing_schema(self, db):
        try:
            integrity = db.execute("PRAGMA integrity_check").fetchone()
            if not integrity or integrity[0] != "ok":
                self._corrupt()
            row = db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
            if row is None or row[0] != _SCHEMA_VERSION:
                self._corrupt()
            expected = {
                "operations", "operation_links", "principal_bindings", "runs", "local_acknowledgements", "run_events", "meta"
            }
            present = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not expected.issubset(present):
                self._corrupt()
        except CliError:
            raise
        except sqlite3.DatabaseError as exc:
            self._corrupt(exc)

    @contextlib.contextmanager
    def _transaction(self, *, create=True):
        db = self._connect(create=create)
        if db is None:
            yield None
            return
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.execute("COMMIT")
        except CliError:
            try:
                db.execute("ROLLBACK")
            except sqlite3.DatabaseError:
                pass
            raise
        except sqlite3.DatabaseError as exc:
            try:
                db.execute("ROLLBACK")
            except sqlite3.DatabaseError:
                pass
            self._corrupt(exc)
        finally:
            db.close()

    def _scope(self, context, kind, payload):
        if not isinstance(context, dict):
            raise CliError("INVALID_CONTEXT", "Ledger context must be an object", 2)
        if kind not in _VALID_KINDS:
            raise CliError("INVALID_OPERATION_KIND", "Unknown mutation kind", 2)
        try:
            service = canonical_url(context.get("base_url"))
        except CliError as exc:
            raise CliError("INVALID_CONTEXT", "Ledger context has no valid service URL", 2) from exc
        auth_ref = context.get("auth_ref")
        if not isinstance(auth_ref, str) or not auth_ref.strip():
            raise CliError("IDENTITY_REQUIRED", "A stable credential lineage is required for receipt scope", 2)
        auth_ref = auth_ref.strip()
        game_id = context.get("game_id")
        if game_id is None and isinstance(payload, dict):
            game_id = payload.get("game_id")
        if not isinstance(game_id, (str, int)) or isinstance(game_id, bool) or not str(game_id):
            raise CliError("TARGET_REQUIRED", "An explicit game ID is required for receipt scope", 2)
        game_id = str(game_id)
        if isinstance(payload, dict) and isinstance(payload.get("game_id"), (str, int)):
            if str(payload["game_id"]) != game_id:
                raise CliError("TARGET_CONFLICT", "Payload game ID does not match the selected target", 4)
        mode = context.get("mode")
        if not isinstance(mode, str) or not mode:
            raise CliError("MODE_REQUIRED", "An explicit mode is required for receipt scope", 2)
        if kind == "practice_reset" and mode != "practice":
            raise CliError("PRACTICE_REQUIRED", "Practice reset receipts require practice mode", 4)
        principal_id = _principal_from_context(context)
        api_day = None
        if kind == "submit" and isinstance(payload, dict):
            day = payload.get("day")
            if type(day) is int and day >= 0:
                api_day = day
        return {
            "service": service,
            "game_id": game_id,
            "mode": mode,
            "auth_ref": auth_ref,
            "principal_id": principal_id,
            "api_day": api_day,
        }

    def _resolved_principal(self, db, auth_ref, supplied=None):
        row = db.execute("SELECT principal_id FROM principal_bindings WHERE auth_ref=?", (auth_ref,)).fetchone()
        bound = row[0] if row else None
        if supplied and bound and supplied != bound:
            raise CliError("IDENTITY_CONFLICT", "Credential lineage is already bound to a different verified principal", 4)
        return supplied or bound

    def _identity_aliases(self, db, principal_id, auth_ref):
        aliases = {auth_ref}
        if principal_id:
            aliases.update(
                row[0] for row in db.execute(
                    "SELECT auth_ref FROM principal_bindings WHERE principal_id=?", (principal_id,)
                )
            )
        return sorted(aliases), principal_id

    def _ensure_epoch(self, db, scope):
        self._resolved_principal(db, scope["auth_ref"], scope["principal_id"])
        row = db.execute(
            "SELECT epoch FROM runs WHERE service=? AND game_id=? AND auth_ref=? AND active=1 "
            "ORDER BY created_at DESC LIMIT 1",
            (scope["service"], scope["game_id"], scope["auth_ref"]),
        ).fetchone()
        if row:
            return row[0]
        epoch_id = str(uuid.uuid4())
        db.execute(
            "INSERT INTO runs(service,game_id,auth_ref,epoch,active,created_at) VALUES(?,?,?,?,1,?)",
            (scope["service"], scope["game_id"], scope["auth_ref"], epoch_id, _utcnow()),
        )
        return epoch_id

    def _active_epochs(self, db, scope):
        principal_id = self._resolved_principal(db, scope["auth_ref"], scope["principal_id"])
        aliases, _ = self._identity_aliases(db, principal_id, scope["auth_ref"])
        marks = ",".join("?" for _ in aliases)
        rows = db.execute(
            f"SELECT DISTINCT epoch FROM runs WHERE service=? AND game_id=? AND active=1 AND auth_ref IN ({marks})",
            [scope["service"], scope["game_id"], *aliases],
        )
        return {row[0] for row in rows}, aliases, principal_id

    def _operation_rows(self, db, scope):
        active_epochs, aliases, principal_id = self._active_epochs(db, scope)
        marks = ",".join("?" for _ in aliases)
        query = (
            "SELECT DISTINCT o.* FROM operations o WHERE o.service=? AND o.game_id=? AND "
            f"(o.auth_ref IN ({marks})"
        )
        values = [scope["service"], scope["game_id"], *aliases]
        if principal_id:
            query += " OR o.principal_id=?"
            values.append(principal_id)
        query += ") ORDER BY o.created_at, o.id"
        return list(db.execute(query, values)), active_epochs

    def _record_from_row(self, db, row):
        def parse(column):
            raw = row[column]
            if raw is None:
                return None
            try:
                return json.loads(raw)
            except (TypeError, ValueError):
                self._corrupt()

        dispatch_state = row["status"]
        operation_status = "unknown" if dispatch_state == "dispatch_possible" else dispatch_state
        links = list(db.execute(
            "SELECT parent_id,relation FROM operation_links WHERE child_id=? ORDER BY relation,parent_id",
            (row["id"],),
        ))
        ack_ids = [link["parent_id"] for link in links if link["relation"] == "ack"]
        parents = [link["parent_id"] for link in links if link["relation"] == "replace"]
        return {
            "id": row["id"],
            "operation_id": row["id"],
            "operation_kind": row["operation_kind"],
            "operation_status": operation_status,
            "dispatch_state": dispatch_state,
            "created_at": row["created_at"],
            "finished_at": row["finished_at"],
            "service": row["service"],
            "mode": row["mode"],
            "game_id": row["game_id"],
            "auth_ref": row["auth_ref"],
            "principal_id": row["principal_id"],
            "epoch": row["epoch"],
            "api_day": row["api_day"],
            "payload_sha256": row["payload_sha256"],
            "payload": parse("payload_json"),
            "request_path": row["request_path"],
            "ack_ids": ack_ids,
            "parent_receipt_ids": parents,
            "risk_ack_ids": [link["parent_id"] for link in links if link["relation"] == "risk_ack"],
            "response": parse("response_json"),
            "error": parse("error_json"),
            "dispatch_count": row["dispatch_count"],
        }

    def _scope_candidates(self, db, scope, kind, payload):
        rows, active_epochs = self._operation_rows(db, scope)
        day = scope["api_day"] if kind == "submit" else None
        principal_id = self._resolved_principal(db, scope["auth_ref"], scope["principal_id"])
        aliases, _ = self._identity_aliases(db, principal_id, scope["auth_ref"])
        marks = ",".join("?" for _ in aliases)
        ack_query = (
            "SELECT id FROM local_acknowledgements WHERE service=? AND game_id=? AND consumed_by IS NULL AND ("
            f"auth_ref IN ({marks})"
        )
        ack_values = [scope["service"], scope["game_id"], *aliases]
        if principal_id:
            ack_query += " OR principal_id=?"
            ack_values.append(principal_id)
        ack_query += ")"
        locally_acknowledged = {row[0] for row in db.execute(ack_query, ack_values)}
        relevant_unresolved = []
        accepted = []
        risk_ack_ids = []
        for row in rows:
            op_kind = row["operation_kind"]
            status = row["status"]
            same_day = kind != "submit" or op_kind != "submit" or row["api_day"] == day
            if not same_day:
                continue
            blocks = (
                kind == "submit" and op_kind in {"submit", "types", "practice_reset"}
                or kind == "types" and op_kind in {"types", "practice_reset"}
                or kind == "practice_reset" and op_kind == "practice_reset"
            )
            if not blocks:
                continue
            if status in _UNRESOLVED:
                dependent_ack = (
                    kind == "submit" and op_kind in {"types", "practice_reset"}
                    or kind == "types" and op_kind == "practice_reset"
                )
                if dependent_ack and row["id"] in locally_acknowledged:
                    risk_ack_ids.append(row["id"])
                    continue
                relevant_unresolved.append(row)
            elif status == "accepted" and op_kind == kind:
                if op_kind == "submit" and row["mode"] == "practice" and row["epoch"] not in active_epochs:
                    continue
                accepted.append(row)

        unresolved_ids = {row["id"] for row in relevant_unresolved}
        parent_to_unknown_child = set()
        for row in db.execute("SELECT parent_id,child_id FROM operation_links WHERE relation IN ('ack','replace')"):
            if row["parent_id"] in unresolved_ids and row["child_id"] in unresolved_ids:
                parent_to_unknown_child.add(row["parent_id"])
        heads = [row for row in relevant_unresolved if row["id"] not in parent_to_unknown_child]
        # A successfully accepted descendant supersedes its accepted ancestor as
        # the current incumbent. Historical receipt rows remain unchanged.
        obsolete = set()
        for row in accepted:
            for child in accepted:
                if child["id"] != row["id"] and row["id"] in self._ancestor_ids(db, child["id"]):
                    obsolete.add(row["id"])
                    break
        accepted_heads = [row for row in accepted if row["id"] not in obsolete]
        return heads, accepted_heads, active_epochs, sorted(set(risk_ack_ids))

    def _ancestor_ids(self, db, operation_id):
        found = set()
        pending = [operation_id]
        while pending:
            current = pending.pop()
            for row in db.execute("SELECT parent_id FROM operation_links WHERE child_id=? AND relation IN ('ack','replace')", (current,)):
                parent = row[0]
                if parent not in found:
                    found.add(parent)
                    pending.append(parent)
        return found

    def _guard_state(self, db, scope, kind, payload, ack_ids, replace, replace_id):
        if type(replace) is not bool:
            raise CliError("INVALID_REPLACE", "replace must be a boolean", 2)
        ack_values = _parse_ack_ids(ack_ids)
        if replace and replace_id is not None:
            raise CliError("INVALID_REPLACE", "Use either replace or replace_id, not both", 2)
        if ack_values and (replace or replace_id is not None):
            raise CliError("INVALID_ACK_IDS", "Unknown acknowledgement and accepted replacement are mutually exclusive", 2)
        heads, accepted, active_epochs, risk_ack_ids = self._scope_candidates(db, scope, kind, payload)
        head_ids = sorted(row["id"] for row in heads)
        selected_replace = None
        if head_ids:
            if ack_values != head_ids:
                raise CliError(
                    "UNKNOWN_OUTCOME_HOLD",
                    "Unresolved mutation receipts block this operation; acknowledge the complete current head set",
                    4,
                    {"required_ack_ids": head_ids},
                    operation_status="not_sent",
                )
        elif ack_values:
            raise CliError("ACK_SCOPE_MISMATCH", "Acknowledgement IDs do not match current blocking receipts", 4,
                           {"required_ack_ids": []}, operation_status="not_sent")

        replace_receipt_ids = []
        if head_ids:
            # Acknowledging every current unknown head is the higher-priority
            # continuation decision. Any accepted incumbents in this exact
            # operation scope are shown in the same summary and linked as parents
            # in T1, including incumbents discovered by a principal merge.
            replace_receipt_ids = sorted(row["id"] for row in accepted)
        elif accepted:
            if kind == "submit" and scope["mode"] == "practice":
                raise CliError("PRACTICE_ALREADY_SUBMITTED", "This practice day already has an accepted submission", 4,
                               {"accepted_receipt_ids": sorted(row["id"] for row in accepted)},
                               operation_status="not_sent")
            if kind in {"submit", "types"}:
                accepted_ids = {row["id"] for row in accepted}
                if replace_id is not None:
                    selected_replace = _uuid_value(replace_id, field="Replacement ID")
                    if selected_replace not in accepted_ids:
                        raise CliError("REPLACE_SCOPE_MISMATCH", "Replacement receipt is not an accepted incumbent in this scope", 4,
                                       {"accepted_receipt_ids": sorted(accepted_ids)}, operation_status="not_sent")
                elif replace:
                    if len(accepted_ids) != 1:
                        raise CliError("REPLACE_RECEIPT_REQUIRED", "Choose the accepted receipt to replace", 4,
                                       {"accepted_receipt_ids": sorted(accepted_ids)}, operation_status="not_sent")
                    selected_replace = next(iter(accepted_ids))
                else:
                    code = "ACCEPTED_SUBMISSION_HOLD" if kind == "submit" else "ACCEPTED_TYPES_HOLD"
                    raise CliError(code, "An accepted receipt requires an explicit replacement decision", 4,
                                   {"accepted_receipt_ids": sorted(accepted_ids)}, operation_status="not_sent")
                replace_receipt_ids = [selected_replace]
            elif replace or replace_id is not None:
                raise CliError("REPLACE_NOT_APPLICABLE", "Replacement is not supported for this operation kind", 4,
                               operation_status="not_sent")
        elif replace or replace_id is not None:
            raise CliError("REPLACE_SCOPE_MISMATCH", "There is no accepted receipt to replace in this scope", 4,
                           operation_status="not_sent")

        epoch = self._ensure_epoch(db, scope)
        return {
            "allowed": True,
            "unknown_heads": [self._record_from_row(db, row) for row in heads],
            "accepted_heads": [self._record_from_row(db, row) for row in accepted],
            "required_ack_ids": head_ids,
            "replace_receipt_id": selected_replace,
            "replace_receipt_ids": replace_receipt_ids,
            "epoch": epoch,
            "ack_ids": ack_values,
            "risk_ack_ids": risk_ack_ids,
        }

    @contextlib.contextmanager
    def lock(self, context, budget):
        """Acquire a cross-process lock for the canonical service/game pair."""
        if not isinstance(context, dict):
            raise CliError("INVALID_CONTEXT", "Ledger context must be an object", 2)
        try:
            service = canonical_url(context.get("base_url"))
        except CliError as exc:
            raise CliError("INVALID_CONTEXT", "Ledger context has no valid service URL", 2) from exc
        game_id = context.get("game_id")
        if not isinstance(game_id, (str, int)) or isinstance(game_id, bool) or not str(game_id):
            raise CliError("TARGET_REQUIRED", "An explicit game ID is required for mutation lock", 2)
        lock_key = hashlib.sha256((service + "\0" + str(game_id)).encode("utf-8")).hexdigest()
        lock_dir = self.state_dir / "locks"
        try:
            lock_dir.mkdir(parents=True, exist_ok=True)
            handle = open(lock_dir / (lock_key + ".lock"), "a+b")
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
                os.fsync(handle.fileno())
        except OSError as exc:
            raise CliError("LOCK_IO_FAILED", "Could not open the local mutation lock", 8) from exc

        acquired = False
        try:
            while not acquired:
                try:
                    if budget is not None:
                        remaining = budget.remaining()
                        if remaining <= 0:
                            raise CliError("MUTATION_LOCKED", "Timed out waiting for the local mutation lock", 4,
                                           operation_status="not_sent")
                    else:
                        remaining = 0.1
                except AttributeError:
                    raise CliError("INVALID_BUDGET", "Lock requires a monotonic Budget", 2)
                try:
                    handle.seek(0)
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    acquired = True
                except OSError:
                    if remaining <= 0:
                        raise CliError("MUTATION_LOCKED", "Timed out waiting for the local mutation lock", 4,
                                       operation_status="not_sent")
                    time.sleep(min(0.05, remaining))
            yield
        finally:
            if acquired:
                try:
                    handle.seek(0)
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
            handle.close()

    def epoch(self, context):
        scope = self._scope(context, "submit", {"game_id": context.get("game_id"), "day": 0})
        try:
            with self._transaction() as db:
                return self._ensure_epoch(db, scope)
        except CliError:
            raise

    def bind_principal(self, context, principal_id, provenance):
        """Bind an auth_ref to explicitly verified identity evidence; preserve union lookup."""
        if not isinstance(principal_id, str) or not principal_id.strip() or not isinstance(provenance, str) or not provenance.strip():
            raise CliError("INVALID_IDENTITY_BINDING", "Principal and provenance are required", 2)
        scope = self._scope(context, "submit", {"game_id": context.get("game_id"), "day": 0})
        principal_id = principal_id.strip()
        auth_ref = scope["auth_ref"]
        with self._transaction() as db:
            existing = db.execute("SELECT principal_id FROM principal_bindings WHERE auth_ref=?", (auth_ref,)).fetchone()
            if existing and existing[0] != principal_id:
                raise CliError("IDENTITY_CONFLICT", "Credential lineage is already bound to a different verified principal", 4)
            db.execute(
                "INSERT INTO principal_bindings(auth_ref,principal_id,provenance,bound_at) VALUES(?,?,?,?) "
                "ON CONFLICT(auth_ref) DO UPDATE SET provenance=excluded.provenance",
                (auth_ref, principal_id, provenance.strip()[:512], _utcnow()),
            )
            return {"auth_ref": auth_ref, "principal_id": principal_id, "provenance": provenance.strip()[:512]}

    def heads(self, context, kind, payload):
        scope = self._scope(context, kind, payload)
        try:
            with self._transaction(create=False) as db:
                if db is None:
                    return []
                heads, _, _, _ = self._scope_candidates(db, scope, kind, payload)
                return [self._record_from_row(db, row) for row in heads]
        except CliError:
            raise

    def guard(self, context, kind, payload, ack_ids=None, replace=False, replace_id=None):
        scope = self._scope(context, kind, payload)
        with self._transaction() as db:
            return self._guard_state(db, scope, kind, payload, ack_ids, replace, replace_id)

    def intent(self, context, kind, payload, ack_ids=None, replace=False, replace_id=None, keep_payload=False,
               request_path=None):
        scope = self._scope(context, kind, payload)
        if type(keep_payload) is not bool:
            raise CliError("INVALID_KEEP_PAYLOAD", "keep_payload must be a boolean", 2)
        if request_path is not None:
            if (not isinstance(request_path, str) or not request_path.startswith("/") or "?" in request_path
                    or "#" in request_path or "\\" in request_path
                    or any(ord(c) < 32 or ord(c) == 127 for c in request_path)):
                raise CliError("INVALID_REQUEST_PATH", "Receipt request path must be a safe absolute API path", 2)
            from urllib.parse import unquote
            if any(part in {".", ".."} for part in unquote(request_path).split("/")):
                raise CliError("INVALID_REQUEST_PATH", "Receipt request path cannot contain traversal", 2)
        try:
            payload_hash = digest(payload)
            payload_json = _clean_json(payload) if keep_payload else None
        except CliError:
            raise
        except Exception as exc:
            raise CliError("INVALID_PAYLOAD", "Mutation payload is not valid JSON data", 2) from exc
        operation_id = str(uuid.uuid4())
        with self._transaction() as db:
            guard = self._guard_state(db, scope, kind, payload, ack_ids, replace, replace_id)
            epoch = guard["epoch"]
            db.execute(
                "INSERT INTO operations(id,operation_kind,status,created_at,service,game_id,mode,auth_ref,principal_id,"
                "epoch,api_day,payload_sha256,payload_json,request_path,dispatch_count) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)",
                (operation_id, kind, "dispatch_possible", _utcnow(), scope["service"], scope["game_id"], scope["mode"],
                 scope["auth_ref"], scope["principal_id"], epoch, scope["api_day"], payload_hash, payload_json,
                 request_path),
            )
            for parent in guard["ack_ids"]:
                db.execute("INSERT INTO operation_links(child_id,parent_id,relation) VALUES(?,?,?)",
                           (operation_id, parent, "ack"))
            for parent in guard["replace_receipt_ids"]:
                db.execute("INSERT INTO operation_links(child_id,parent_id,relation) VALUES(?,?,?)",
                           (operation_id, parent, "replace"))
            if guard["risk_ack_ids"]:
                aliases, principal_id = self._identity_aliases(
                    db, self._resolved_principal(db, scope["auth_ref"], scope["principal_id"]), scope["auth_ref"]
                )
                marks = ",".join("?" for _ in aliases)
                for parent in guard["risk_ack_ids"]:
                    db.execute("INSERT INTO operation_links(child_id,parent_id,relation) VALUES(?,?,?)",
                               (operation_id, parent, "risk_ack"))
                    db.execute(
                        f"UPDATE local_acknowledgements SET consumed_by=?,consumed_at=? WHERE id=? AND service=? "
                        f"AND game_id=? AND consumed_by IS NULL AND (auth_ref IN ({marks}) OR principal_id=?)",
                        [operation_id, _utcnow(), parent, scope["service"], scope["game_id"], *aliases, principal_id],
                    )
            return operation_id

    def finish(self, operation_id, status, response=None, error=None):
        operation_id = _uuid_value(operation_id, field="Operation ID")
        if status not in _VALID_OUTCOMES:
            raise CliError("INVALID_OPERATION_STATUS", "Outcome must be not_sent, accepted, rejected, or unknown", 2)
        response_json = _clean_json(response) if response is not None else None
        error_json = _clean_json(error, limit=1024 * 1024) if error is not None else None
        with self._transaction(create=False) as db:
            if db is None:
                self._corrupt()
            row = db.execute("SELECT * FROM operations WHERE id=?", (operation_id,)).fetchone()
            if row is None:
                raise CliError("RECEIPT_NOT_FOUND", "No receipt exists for this operation ID", 4)
            if row["status"] not in {"dispatch_possible"}:
                if row["status"] == status:
                    return self._record_from_row(db, row)
                raise CliError("RECEIPT_FINAL", "A finalized receipt outcome cannot be changed", 4)
            now = _utcnow()
            db.execute(
                "UPDATE operations SET status=?,finished_at=?,response_json=?,error_json=? WHERE id=?",
                (status, now, response_json, error_json, operation_id),
            )
            if status == "accepted" and row["operation_kind"] == "practice_reset":
                principal_id = self._resolved_principal(db, row["auth_ref"], row["principal_id"])
                aliases, _ = self._identity_aliases(
                    db, principal_id, row["auth_ref"]
                )
                marks = ",".join("?" for _ in aliases)
                db.execute(
                    f"UPDATE runs SET active=0,closed_at=?,close_reason='accepted practice reset',reset_operation_id=? "
                    f"WHERE service=? AND game_id=? AND active=1 AND auth_ref IN ({marks})",
                    [now, operation_id, row["service"], row["game_id"], *aliases],
                )
                new_epoch = str(uuid.uuid4())
                for alias in aliases:
                    db.execute(
                        "INSERT INTO runs(service,game_id,auth_ref,epoch,active,created_at,reset_operation_id) "
                        "VALUES(?,?,?,?,1,?,?)",
                        (row["service"], row["game_id"], alias, new_epoch, now, operation_id),
                    )
                    db.execute(
                        "INSERT INTO run_events(epoch,service,game_id,auth_ref,event_type,reason,receipt_ids_json,created_at) "
                        "VALUES(?,?,?,?,?,?,?,?)",
                        (new_epoch, row["service"], row["game_id"], alias, "accepted_reset",
                         "reset accepted by adapter", _json_dump([operation_id]), now),
                    )
            updated = db.execute("SELECT * FROM operations WHERE id=?", (operation_id,)).fetchone()
            return self._record_from_row(db, updated)

    def show(self, operation_id):
        operation_id = _uuid_value(operation_id, field="Operation ID")
        try:
            with self._transaction(create=False) as db:
                if db is None:
                    return None
                row = db.execute("SELECT * FROM operations WHERE id=?", (operation_id,)).fetchone()
                return self._record_from_row(db, row) if row else None
        except CliError:
            raise

    def list(self):
        try:
            with self._transaction(create=False) as db:
                if db is None:
                    return []
                rows = list(db.execute("SELECT * FROM operations ORDER BY created_at DESC,id DESC"))
                return [self._record_from_row(db, row) for row in rows]
        except CliError:
            raise

    def acknowledge(self, ids, reason, context=None):
        values = _parse_ack_ids(ids)
        if not values:
            raise CliError("INVALID_ACK_IDS", "At least one receipt ID is required", 2)
        if not isinstance(reason, str) or not reason.strip():
            raise CliError("REASON_REQUIRED", "A reason is required to acknowledge uncertain types", 2)
        if not isinstance(context, dict):
            raise CliError("TARGET_REQUIRED", "Acknowledging types requires an explicit target context", 2)
        scope = self._scope(context, "types", {"game_id": context.get("game_id")})
        with self._transaction(create=False) as db:
            if db is None:
                self._corrupt()
            heads, _, _, _ = self._scope_candidates(db, scope, "types", {"game_id": scope["game_id"]})
            current = sorted(row["id"] for row in heads if row["operation_kind"] == "types")
            if values != current or not current:
                raise CliError("ACK_SCOPE_MISMATCH", "Only the complete current set of unknown types heads can be acknowledged", 4,
                               {"required_ack_ids": current})
            principal_id = self._resolved_principal(db, scope["auth_ref"], scope["principal_id"])
            for receipt_id in values:
                db.execute(
                    "INSERT INTO local_acknowledgements(id,service,game_id,auth_ref,principal_id,reason,created_at,consumed_by,consumed_at) "
                    "VALUES(?,?,?,?,?,?,?,NULL,NULL) ON CONFLICT(id,service,game_id,auth_ref) DO UPDATE SET "
                    "principal_id=excluded.principal_id,reason=excluded.reason,created_at=excluded.created_at,consumed_by=NULL,consumed_at=NULL",
                    (receipt_id, scope["service"], scope["game_id"], scope["auth_ref"], principal_id,
                     reason.strip()[:2048], _utcnow()),
                )
            return {"acknowledged_ids": values, "reason": reason.strip()[:2048], "operation_status": "unknown"}

    def new_run(self, context, reason, ack_reset_ids=None, external_reset=False):
        if not isinstance(context, dict):
            raise CliError("INVALID_CONTEXT", "Ledger context must be an object", 2)
        if not isinstance(reason, str) or not reason.strip():
            raise CliError("REASON_REQUIRED", "A reason is required to create a practice run", 2)
        if context.get("mode") != "practice":
            raise CliError("PRACTICE_REQUIRED", "A new local run can only be declared for practice mode", 4)
        if type(external_reset) is not bool:
            raise CliError("INVALID_EXTERNAL_RESET", "external_reset must be a boolean", 2)
        ack_values = _parse_ack_ids(ack_reset_ids)
        if external_reset and ack_values:
            raise CliError("INVALID_RESET_ACK", "external_reset and ack_reset_ids are mutually exclusive", 2)
        scope = self._scope(context, "practice_reset", {"game_id": context.get("game_id")})
        with self._transaction() as db:
            heads, _, _, _ = self._scope_candidates(db, scope, "practice_reset", {"game_id": scope["game_id"]})
            reset_heads = sorted(row["id"] for row in heads if row["operation_kind"] == "practice_reset")
            if reset_heads and not external_reset and ack_values != reset_heads:
                raise CliError("RESET_ACK_REQUIRED", "A pending reset requires acknowledgement of all current reset heads", 4,
                               {"required_ack_ids": reset_heads})
            if not reset_heads and not external_reset and not ack_values:
                raise CliError("RESET_EVIDENCE_REQUIRED", "A new practice run requires reset receipt IDs or an external reset declaration", 4)
            if not reset_heads and ack_values:
                raise CliError("ACK_SCOPE_MISMATCH", "Reset acknowledgement IDs do not match current reset heads", 4,
                               {"required_ack_ids": []})
            if external_reset and reset_heads:
                raise CliError("RESET_ACK_REQUIRED", "Pending reset receipts must be acknowledged by ID", 4,
                               {"required_ack_ids": reset_heads})
            current = self._ensure_epoch(db, scope)
            principal_id = self._resolved_principal(db, scope["auth_ref"], scope["principal_id"])
            aliases, _ = self._identity_aliases(db, principal_id, scope["auth_ref"])
            marks = ",".join("?" for _ in aliases)
            now = _utcnow()
            db.execute(
                f"UPDATE runs SET active=0,closed_at=?,close_reason=? WHERE service=? AND game_id=? AND active=1 AND auth_ref IN ({marks})",
                [now, "external reset: " + reason.strip()[:512] if external_reset else "acknowledged reset: " + reason.strip()[:512],
                 scope["service"], scope["game_id"], *aliases],
            )
            new_epoch = str(uuid.uuid4())
            for alias in aliases:
                db.execute(
                    "INSERT INTO runs(service,game_id,auth_ref,epoch,active,created_at,close_reason) VALUES(?,?,?,?,1,?,?)",
                    (scope["service"], scope["game_id"], alias, new_epoch, now, reason.strip()[:2048]),
                )
                db.execute(
                    "INSERT INTO run_events(epoch,service,game_id,auth_ref,event_type,reason,receipt_ids_json,created_at) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    (new_epoch, scope["service"], scope["game_id"], alias,
                     "ack_reset" if ack_values else "external_reset", reason.strip()[:2048],
                     _json_dump(ack_values), now),
                )
            for reset_id in ack_values:
                db.execute(
                    "INSERT INTO local_acknowledgements(id,service,game_id,auth_ref,principal_id,reason,created_at,consumed_by,consumed_at) "
                    "VALUES(?,?,?,?,?,?,?,NULL,NULL) ON CONFLICT(id,service,game_id,auth_ref) DO UPDATE SET "
                    "principal_id=excluded.principal_id,reason=excluded.reason,created_at=excluded.created_at,consumed_by=NULL,consumed_at=NULL",
                    (reset_id, scope["service"], scope["game_id"], scope["auth_ref"], principal_id,
                     reason.strip()[:2048], now),
                )
            return {
                "epoch": new_epoch,
                "previous_epoch": current,
                "reason": reason.strip()[:2048],
                "external_reset": external_reset,
                "ack_reset_ids": ack_values,
                "unknown_holds_preserved": True,
            }
