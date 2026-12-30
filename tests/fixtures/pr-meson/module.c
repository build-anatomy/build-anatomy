#include <Python.h>
#include "value.h"

static PyObject *value(PyObject *self, PyObject *args) {
    return PyLong_FromLong(ANSWER);
}
static PyMethodDef methods[] = {
    {"value", value, METH_NOARGS, "Return the fixture value."},
    {NULL, NULL, 0, NULL}
};
static struct PyModuleDef module = {
    PyModuleDef_HEAD_INIT, "_core", NULL, -1, methods
};
PyMODINIT_FUNC PyInit__core(void) { return PyModule_Create(&module); }
