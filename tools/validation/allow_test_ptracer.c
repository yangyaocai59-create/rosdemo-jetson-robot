/* Test-only: allow one parent test runner and its descendants to inspect
 * the isolated candidate process. Never use this shim on the normal stack. */
#define _GNU_SOURCE
#include <errno.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <unistd.h>

__attribute__((constructor)) static void allow_test_ptracer(void)
{
  char exe[PATH_MAX];
  const ssize_t n = readlink("/proc/self/exe", exe, sizeof(exe)-1);
  if (n <= 0) {return;}
  exe[n] = '\0';
  if (strcmp(exe, "/tmp/rosdemo_base_debug_overlay/rosdemo_base/lib/rosdemo_base/rosdemo_base_driver") != 0) {return;}
  const char * text = getenv("ROSDEMO_TEST_PTRACER_PID");
  if (!text || !*text) {return;}
  errno = 0;
  char * end = NULL;
  const long pid = strtol(text, &end, 10);
  if (errno || !end || *end || pid <= 1 || pid > INT_MAX) {return;}
  const int status = prctl(PR_SET_PTRACER, (unsigned long)pid, 0UL, 0UL, 0UL);
  if (status != 0) {
    static const char warning[] = "TEST_ONLY: ptracer permission unavailable\n";
    const ssize_t written = write(STDERR_FILENO, warning, sizeof(warning)-1);
    (void)written;
  }
}
