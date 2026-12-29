"""Public errors shared by CLI, API, storage and replay adapters."""
class CliError(Exception):
    def __init__(self, code, message, exit_code=2, details=None, operation_status=None, operation_id=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code
        self.details = details or {}
        self.operation_status = operation_status
        self.operation_id = operation_id
