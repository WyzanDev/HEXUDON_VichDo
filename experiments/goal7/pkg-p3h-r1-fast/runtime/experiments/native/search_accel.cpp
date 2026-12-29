// CPython extension: exact integer ALNS repair over a cached travel-time matrix.
// This replaces repeated Python route-object lookups, not the search policy.
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <algorithm>
#include <map>
#include <set>
#include <stdexcept>
#include <tuple>
#include <unordered_map>
#include <vector>

using Row=std::vector<int>;
using Goals=std::vector<Row>;
struct Problem {
    Row positions, times, starts, patrols, brands, stocks;
    std::unordered_map<int,int> index;
    int n=0, steps=0;
    int distance(int a,int b) const {return times[a*n+b];}
    int length(const Row& row,int agent) const {
        int result=0, previous=starts[agent];
        for(int target:row){result+=distance(previous,target);previous=target;}
        return result;
    }
    int insertion(const Row& row,int agent,int slot,int target) const {
        int before=slot ? row[slot-1] : starts[agent];
        int result=distance(before,target);
        if(slot<(int)row.size())result+=distance(target,row[slot])-distance(before,row[slot]);
        return result;
    }
};
static Row integers(PyObject* object) {
    PyObject* seq=PySequence_Fast(object,"Expected a sequence of integers");
    if(!seq)throw std::invalid_argument("Expected integer sequence");
    Row result;
    auto n=PySequence_Fast_GET_SIZE(seq);result.reserve(n);
    for(Py_ssize_t i=0;i<n;++i){
        long value=PyLong_AsLong(PySequence_Fast_GET_ITEM(seq,i));
        if(PyErr_Occurred()){Py_DECREF(seq);throw std::invalid_argument("Invalid integer");}
        if(value < -1000000000L || value > 1000000000L){Py_DECREF(seq);throw std::invalid_argument("Integer outside native range");}
        result.push_back((int)value);
    }
    Py_DECREF(seq);return result;
}
static Row indexed(Problem& p,PyObject* object){
    Row row=integers(object);
    for(int& pos:row){auto it=p.index.find(pos);if(it==p.index.end())throw std::invalid_argument("Unknown goal cell");pos=it->second;}
    return row;
}
static Goals goals(Problem& p,PyObject* object){
    PyObject* seq=PySequence_Fast(object,"Expected fleet goals");
    if(!seq)throw std::invalid_argument("Expected fleet goals");
    if(PySequence_Fast_GET_SIZE(seq)!=(Py_ssize_t)p.starts.size()){Py_DECREF(seq);throw std::invalid_argument("Agent count mismatch");}
    Goals result;
    try {for(Py_ssize_t i=0;i<PySequence_Fast_GET_SIZE(seq);++i) result.push_back(indexed(p,PySequence_Fast_GET_ITEM(seq,i)));}
    catch(...){Py_DECREF(seq);throw;}
    Py_DECREF(seq);return result;
}
static PyObject* output(const Problem& p,const Goals& rows){
    PyObject* result=PyTuple_New(rows.size());
    if(!result)return nullptr;
    for(size_t i=0;i<rows.size();++i){
        PyObject* row=PyTuple_New(rows[i].size());
        if(!row){Py_DECREF(result);return nullptr;}
        for(size_t j=0;j<rows[i].size();++j){
            PyObject* value=PyLong_FromLong(p.positions[rows[i][j]]);
            if(!value){Py_DECREF(row);Py_DECREF(result);return nullptr;}
            PyTuple_SET_ITEM(row,j,value);
        }
        PyTuple_SET_ITEM(result,i,row);
    }
    return result;
}
static Problem* problem(PyObject* capsule){
    void* ptr=PyCapsule_GetPointer(capsule,"hexudon.search_problem");
    if(!ptr)throw std::invalid_argument("Invalid search problem capsule");
    return static_cast<Problem*>(ptr);
}
static void destroy(PyObject* capsule){
    auto* ptr=static_cast<Problem*>(PyCapsule_GetPointer(capsule,"hexudon.search_problem"));
    delete ptr;
}
static PyObject* create(PyObject*,PyObject* args){
    PyObject *positions,*times,*starts,*patrols,*brands,*stocks;int steps;
    if(!PyArg_ParseTuple(args,"OOOOOOi",&positions,&times,&starts,&patrols,&brands,&stocks,&steps))return nullptr;
    Problem* p=nullptr;
    try {
        p=new Problem;
        p->positions=integers(positions);p->times=integers(times);p->starts=integers(starts);
        p->patrols=integers(patrols);p->brands=integers(brands);p->stocks=integers(stocks);p->steps=steps;p->n=p->positions.size();
        if(p->n<1||p->n>2048||steps<0||p->times.size()!=(size_t)p->n*p->n||p->brands.size()!=(size_t)p->n||p->stocks.size()!=(size_t)p->n)throw std::invalid_argument("Invalid matrix dimensions");
        if(!std::is_sorted(p->positions.begin(),p->positions.end())||std::adjacent_find(p->positions.begin(),p->positions.end())!=p->positions.end())throw std::invalid_argument("Positions must be strictly sorted");
        for(int i=0;i<p->n;++i)p->index[p->positions[i]]=i;
        for(int value:p->times)if(value<0||value>1000000)throw std::invalid_argument("Invalid travel time");
        for(int value:p->starts)if(value<0||value>=p->n)throw std::invalid_argument("Invalid start index");
        for(int value:p->patrols)if(value<0||value>=(int)p->starts.size())throw std::invalid_argument("Invalid patrol index");
        PyObject* capsule=PyCapsule_New(p,"hexudon.search_problem",destroy);
        if(!capsule)delete p;
        return capsule;
    }catch(const std::exception& e){delete p;PyErr_SetString(PyExc_ValueError,e.what());return nullptr;}
}
static PyObject* repair(PyObject*,PyObject* args){
    PyObject *capsule,*input,*jobs;
    if(!PyArg_ParseTuple(args,"OOO",&capsule,&input,&jobs))return nullptr;
    try {
        Problem& p=*problem(capsule);Goals rows=goals(p,input);Row remaining=indexed(p,jobs);
        while(!remaining.empty()){
            std::set<int> existing;Row counts(p.n,0), lengths(rows.size(),0);
            for(const Row& row:rows)for(int pos:row){existing.insert(p.brands[pos]);++counts[pos];}
            for(int i:p.patrols)lengths[i]=p.length(rows[i],i);
            bool found=false;std::tuple<bool,int,int,int,int> rank;
            int selected_job=0,selected_agent=0,selected_slot=0;
            for(int job=0;job<(int)remaining.size();++job){
                int pos=remaining[job];if(counts[pos]>=p.stocks[pos])continue;
                std::vector<std::tuple<int,int,int>> insertions;
                for(int i:p.patrols){
                    if(std::find(rows[i].begin(),rows[i].end(),pos)!=rows[i].end())continue;
                    for(int slot=0;slot<=(int)rows[i].size();++slot){
                        int delta=p.insertion(rows[i],i,slot,pos);
                        if(lengths[i]+delta<=p.steps)insertions.emplace_back(delta,i,slot);
                    }
                }
                if(insertions.empty())continue;
                std::sort(insertions.begin(),insertions.end());
                auto [delta,i,slot]=insertions[0];
                int regret=insertions.size()>1 ? std::get<0>(insertions[1])-delta : p.steps;
                auto value=std::make_tuple(!existing.count(p.brands[pos]),regret,-delta,-p.positions[pos],-job);
                if(!found||value>rank){found=true;rank=value;selected_job=job;selected_agent=i;selected_slot=slot;}
            }
            if(!found)break;
            rows[selected_agent].insert(rows[selected_agent].begin()+selected_slot,remaining[selected_job]);
            remaining.erase(remaining.begin()+selected_job);
        }
        return output(p,rows);
    }catch(const std::exception& e){PyErr_SetString(PyExc_ValueError,e.what());return nullptr;}
}
static PyMethodDef methods[]={
    {"create",create,METH_VARARGS,"Create an immutable compact travel-time problem."},
    {"repair",repair,METH_VARARGS,"Exact counterpart of deterministic regret repair."},
    {nullptr,nullptr,0,nullptr}
};
static PyModuleDef module={PyModuleDef_HEAD_INIT,"_hexudon_search",nullptr,-1,methods};
PyMODINIT_FUNC PyInit__hexudon_search(){return PyModule_Create(&module);}
