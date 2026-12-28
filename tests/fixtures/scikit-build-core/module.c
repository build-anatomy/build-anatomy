#include <Python.h>
int answer(void);
static PyObject *value(PyObject *self, PyObject *args) {return PyLong_FromLong(answer());}
static PyMethodDef methods[] = {{"value", value, METH_NOARGS, "Return a value."}, {NULL, NULL, 0, NULL}};
static struct PyModuleDef module = {PyModuleDef_HEAD_INIT, "_core", NULL, -1, methods};
PyMODINIT_FUNC PyInit__core(void) {return PyModule_Create(&module);}
