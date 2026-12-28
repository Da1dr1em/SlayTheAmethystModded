/* Experimental Android child process: CPython is part of the APK runtime.
 * This executable has a .so name for APK native-lib packaging, not dlopen.
 * argv: runner <runtime-root> <prepare|run|probe> <session> <port> [--allow-autoplay|--profile=policy|--profile=map|--profile=full]
 */
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <signal.h>
#include <sys/prctl.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc < 5 || argc > 6 || (strcmp(argv[2], "prepare") && strcmp(argv[2], "run") && strcmp(argv[2], "probe")) ||
        (argc == 6 && strcmp(argv[5], "--allow-autoplay") && strcmp(argv[5], "--profile=policy") && strcmp(argv[5], "--profile=map") && strcmp(argv[5], "--profile=full"))) {
        fputs("usage: runner RUNTIME_ROOT prepare|run|probe SESSION PORT [--allow-autoplay|--profile=policy|--profile=map|--profile=full]\n", stderr);
        return 2;
    }
    pid_t parent = getppid();
    if (parent <= 1 || prctl(PR_SET_PDEATHSIG, SIGTERM) || getppid() != parent) return 3;
    /* Restrict environment override and unbounded BLAS thread pools. */
    const char *threads = getenv("APOTHEOSIS_BLAS_THREADS");
    if (!threads || (strcmp(threads,"1") && strcmp(threads,"2"))) threads = "1";
    setenv("OPENBLAS_NUM_THREADS", threads, 1);
    setenv("OMP_NUM_THREADS", "1", 1);
    setenv("RAYON_NUM_THREADS", "1", 1);
    PyConfig config;
    PyConfig_InitIsolatedConfig(&config);
    config.parse_argv = 0;
    config.write_bytecode = 0;
    config.buffered_stdio = 0;
    // Nonempty sys.executable is required by CPython Android's _android_support
    // to preserve the CommunicationMod stdin/stdout pipes instead of Logcat.
    PyStatus status = PyConfig_SetBytesString(&config, &config.program_name, argv[0]);
    if (PyStatus_Exception(status)) goto fail;
    status = PyConfig_SetBytesString(&config, &config.executable, argv[0]);
    if (PyStatus_Exception(status)) goto fail;
    status = PyConfig_SetBytesString(&config, &config.home, argv[1]);
    if (PyStatus_Exception(status)) goto fail;
    const char *module = "mobile_agent";
    status = PyConfig_SetBytesString(&config, &config.run_module, module);
    if (PyStatus_Exception(status)) goto fail;
    char *py_argv[] = { (char*)module, argv[2], argv[1], argv[3], argv[4], argc == 6 ? argv[5] : NULL };
    status = PyConfig_SetBytesArgv(&config, argc, py_argv);
    if (PyStatus_Exception(status)) goto fail;
    status = Py_InitializeFromConfig(&config);
    if (PyStatus_Exception(status)) goto fail;
    PyConfig_Clear(&config);
    return Py_RunMain();
fail:
    PyConfig_Clear(&config);
    Py_ExitStatusException(status);
    return 1;
}
