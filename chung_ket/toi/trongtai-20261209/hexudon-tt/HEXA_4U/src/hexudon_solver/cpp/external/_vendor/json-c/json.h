#ifndef HEXUDON_MINIMAL_JSON_C_H
#define HEXUDON_MINIMAL_JSON_C_H

/*
 * Minimal ABI declarations used by the two bundled Mobile planners.
 * They intentionally avoid json-c internals and target the stable public C API.
 * A system json-c header, when available earlier on the include path, is also
 * compatible with these sources.
 */

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef int json_bool;
struct json_object;
struct json_tokener;

enum json_type {
    json_type_null,
    json_type_boolean,
    json_type_double,
    json_type_int,
    json_type_object,
    json_type_array,
    json_type_string
};

enum json_tokener_error {
    json_tokener_success = 0
};

struct json_object_iterator {
    const void *opaque_;
};

#define JSON_C_TO_STRING_PLAIN 0
#define JSON_C_TO_STRING_PRETTY 2

struct json_tokener *json_tokener_new(void);
void json_tokener_free(struct json_tokener *tok);
struct json_object *json_tokener_parse(const char *str);
struct json_object *json_tokener_parse_ex(struct json_tokener *tok, const char *str, int len);
enum json_tokener_error json_tokener_get_error(struct json_tokener *tok);

json_bool json_object_is_type(const struct json_object *obj, enum json_type type);
int json_object_get_int(const struct json_object *obj);
double json_object_get_double(const struct json_object *obj);
const char *json_object_get_string(struct json_object *obj);
struct json_object *json_object_get(struct json_object *obj);
int json_object_put(struct json_object *obj);

size_t json_object_array_length(const struct json_object *obj);
struct json_object *json_object_array_get_idx(const struct json_object *obj, size_t idx);
int json_object_array_add(struct json_object *obj, struct json_object *value);

json_bool json_object_object_get_ex(const struct json_object *obj, const char *key, struct json_object **value);
int json_object_object_add(struct json_object *obj, const char *key, struct json_object *value);

struct json_object *json_object_new_object(void);
struct json_object *json_object_new_array(void);
struct json_object *json_object_new_int(int value);
struct json_object *json_object_new_boolean(json_bool value);
struct json_object *json_object_new_string(const char *value);
const char *json_object_to_json_string_ext(struct json_object *obj, int flags);

struct json_object_iterator json_object_iter_begin(struct json_object *obj);
struct json_object_iterator json_object_iter_end(const struct json_object *obj);
void json_object_iter_next(struct json_object_iterator *iter);
const char *json_object_iter_peek_name(const struct json_object_iterator *iter);
struct json_object *json_object_iter_peek_value(const struct json_object_iterator *iter);
json_bool json_object_iter_equal(const struct json_object_iterator *a, const struct json_object_iterator *b);

#ifdef __cplusplus
}
#endif

#endif
