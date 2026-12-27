"""Optional: install as sitecustomize.py in the Python environment that routes and the evaluator use.
Every library then runs one thread per process unless the caller sets the variable. Lesson from a shared machine:
one route started 120 processes and a cone solver's own thread pool (one thread per core, not covered by
OMP_NUM_THREADS) drove the load into the thousands. On Windows the process also takes a below-normal priority, so
that the machine keeps answering when all cores are busy."""
import os
for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS", "RAYON_NUM_THREADS"):
    os.environ.setdefault(_k, "1")
if os.name == "nt":
    try:
        import ctypes
        _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        _k32.GetCurrentProcess.restype = ctypes.c_void_p
        _k32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        _k32.SetPriorityClass(_k32.GetCurrentProcess(), 0x4000)   # BELOW_NORMAL_PRIORITY_CLASS
    except Exception:
        pass
