/* Test-only LD_PRELOAD shim. Never use with a real robot process. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdatomic.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

typedef int (*publish_fn)(const void *, const void *, void *);
typedef const char * (*topic_fn)(const void *);

#ifndef TEST_STALL_SECONDS
#define TEST_STALL_SECONDS 0
#define TEST_STALL_NANOSECONDS 800000000
#endif

int rcl_publish(const void * publisher, const void * message, void * allocation)
{
  static _Atomic int injected = 0;
  static struct timespec first = {0, 0};
  publish_fn original = (publish_fn)dlsym(RTLD_NEXT, "rcl_publish");
  topic_fn topic = (topic_fn)dlsym(RTLD_NEXT, "rcl_publisher_get_topic_name");
  if (!original || !topic) {return 1;}
  const char * name = topic(publisher);
  if (name && strcmp(name, "/pty_injection/imu") == 0) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    if (first.tv_sec == 0) {first = now;}
    if (now.tv_sec - first.tv_sec >= 4 && atomic_exchange(&injected, 1) == 0) {
      static const char note[] = "TEST_ONLY: injected stall into virtual IMU publish\n";
      const ssize_t written = write(STDERR_FILENO, note, sizeof(note)-1);
      (void)written;
      struct timespec wait = {TEST_STALL_SECONDS, TEST_STALL_NANOSECONDS};
      nanosleep(&wait, NULL);
    }
  }
  return original(publisher, message, allocation);
}
