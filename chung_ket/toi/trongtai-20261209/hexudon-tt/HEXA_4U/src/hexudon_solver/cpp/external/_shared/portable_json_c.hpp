#pragma once
// Plan-only JSON compatibility layer for native Windows builds.
// Ordered objects preserve the iteration order used by json-c and solver ties.
#include <nlohmann/json.hpp>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

using json_bool = int;
enum json_type {json_type_null,json_type_boolean,json_type_double,json_type_int,json_type_object,json_type_array,json_type_string};
enum json_tokener_error {json_tokener_success=0,json_tokener_error_parse=1};
constexpr int JSON_C_TO_STRING_PLAIN=0,JSON_C_TO_STRING_PRETTY=2;
struct json_object {
    json_type type=json_type_null;
    int refs=1;
    nlohmann::json atom=nullptr;
    std::vector<json_object*> arr;
    std::vector<std::pair<std::string,json_object*>> obj;
    std::string rendered;
};
struct json_tokener {json_tokener_error error=json_tokener_success;};
struct json_object_iterator {const json_object* object; size_t index;};
inline json_object* json_object_get(json_object* p){if(p)++p->refs;return p;}
inline int json_object_put(json_object* p){if(!p)return 0;if(--p->refs)return 0;for(auto* a:p->arr)json_object_put(a);for(auto& a:p->obj)json_object_put(a.second);delete p;return 1;}
inline json_object* portable_from_json(const nlohmann::ordered_json& j){
    auto* p=new json_object;
    if(j.is_null())p->type=json_type_null;
    else if(j.is_boolean()){p->type=json_type_boolean;p->atom=j;}
    else if(j.is_number_integer()||j.is_number_unsigned()){p->type=json_type_int;p->atom=j;}
    else if(j.is_number_float()){p->type=json_type_double;p->atom=j;}
    else if(j.is_string()){p->type=json_type_string;p->atom=j;}
    else if(j.is_array()){p->type=json_type_array;for(const auto& v:j)p->arr.push_back(portable_from_json(v));}
    else {p->type=json_type_object;for(auto it=j.begin();it!=j.end();++it)p->obj.emplace_back(it.key(),portable_from_json(it.value()));}
    return p;
}
inline nlohmann::ordered_json portable_to_json(const json_object* p){
    if(!p)return nullptr;
    if(p->type==json_type_array){auto r=nlohmann::ordered_json::array();for(auto* x:p->arr)r.push_back(portable_to_json(x));return r;}
    if(p->type==json_type_object){auto r=nlohmann::ordered_json::object();for(auto& x:p->obj)r[x.first]=portable_to_json(x.second);return r;}
    return p->atom;
}
inline json_tokener* json_tokener_new(){return new json_tokener;}
inline void json_tokener_free(json_tokener* p){delete p;}
inline json_object* json_tokener_parse_ex(json_tokener* t,const char* s,int n){try{auto j=nlohmann::ordered_json::parse(s,s+n);t->error=json_tokener_success;return portable_from_json(j);}catch(...){t->error=json_tokener_error_parse;return nullptr;}}
inline json_tokener_error json_tokener_get_error(json_tokener* t){return t->error;}
inline json_object* json_tokener_parse(const char* s){json_tokener t;return json_tokener_parse_ex(&t,s,int(std::strlen(s)));}
inline json_bool json_object_is_type(const json_object* p,json_type t){return p?p->type==t:t==json_type_null;}
inline int json_object_get_int(const json_object* p){if(!p)return 0;if(p->type==json_type_boolean)return p->atom.get<bool>();if(p->atom.is_number())return int(p->atom.get<double>());return 0;}
inline double json_object_get_double(const json_object* p){return p&&p->atom.is_number()?p->atom.get<double>():double(json_object_get_int(p));}
inline const char* json_object_get_string(json_object* p){if(p->type==json_type_string){p->rendered=p->atom.get<std::string>();return p->rendered.c_str();}p->rendered=portable_to_json(p).dump();return p->rendered.c_str();}
inline size_t json_object_array_length(const json_object* p){return p?p->arr.size():0;}
inline json_object* json_object_array_get_idx(const json_object* p,size_t i){return p&&i<p->arr.size()?p->arr[i]:nullptr;}
inline int json_object_array_add(json_object* p,json_object* v){p->arr.push_back(v);return 0;}
inline json_bool json_object_object_get_ex(const json_object* p,const char* k,json_object** v){if(p)for(auto& x:p->obj)if(x.first==k){*v=x.second;return 1;}*v=nullptr;return 0;}
inline int json_object_object_add(json_object* p,const char* k,json_object* v){for(auto& x:p->obj)if(x.first==k){json_object_put(x.second);x.second=v;return 0;}p->obj.emplace_back(k,v);return 0;}
inline json_object* json_object_new_object(){auto* p=new json_object;p->type=json_type_object;return p;}
inline json_object* json_object_new_array(){auto* p=new json_object;p->type=json_type_array;return p;}
inline json_object* json_object_new_int(int v){auto* p=new json_object;p->type=json_type_int;p->atom=v;return p;}
inline json_object* json_object_new_boolean(json_bool v){auto* p=new json_object;p->type=json_type_boolean;p->atom=bool(v);return p;}
inline json_object* json_object_new_string(const char* v){auto* p=new json_object;p->type=json_type_string;p->atom=v;return p;}
inline const char* json_object_to_json_string_ext(json_object* p,int f){p->rendered=portable_to_json(p).dump(f==JSON_C_TO_STRING_PRETTY?2:-1);return p->rendered.c_str();}
inline json_object_iterator json_object_iter_begin(json_object* p){return {p,0};}
inline json_object_iterator json_object_iter_end(const json_object* p){return {p,p->obj.size()};}
inline void json_object_iter_next(json_object_iterator* i){++i->index;}
inline const char* json_object_iter_peek_name(const json_object_iterator* i){return i->object->obj[i->index].first.c_str();}
inline json_object* json_object_iter_peek_value(const json_object_iterator* i){return i->object->obj[i->index].second;}
inline json_bool json_object_iter_equal(const json_object_iterator* a,const json_object_iterator* b){return a->object==b->object&&a->index==b->index;}
