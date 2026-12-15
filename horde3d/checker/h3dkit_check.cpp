// h3dcheck's code built into h3dkit, the library form of the kit. Windows Smart App Control blocks unsigned
// programs but lets Python load an unsigned library, so the checker can run inside Python (horde3d_run.py).
#define main h3dcheck_entry
#include "h3dcheck.cpp"
#undef main
