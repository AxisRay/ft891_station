/* Minimal POSIX compatibility layer for the standalone WDSP EMNR/NNR blocks.
 * WDSP upstream license and notices are in LICENSE.txt. */
#ifndef AIRSPY_WDSP_COMM_H
#define AIRSPY_WDSP_COMM_H
#include <errno.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <fftw3.h>
#include "wdsp_align.h"
#define PI 3.14159265358979323846
typedef double complex[2];
#define malloc0(n) calloc(1, (n))
#define PORT
#define __declspec(x)
#define min(a,b) ((a) < (b) ? (a) : (b))
#define max(a,b) ((a) > (b) ? (a) : (b))
#define mlog10(x) log10(x)
/* Keep model loading diagnostics available in the container logs. */
#define dprintf(...) fprintf(stderr, __VA_ARGS__)
#include "emnr.h"
#include "nnr.h"
#endif
