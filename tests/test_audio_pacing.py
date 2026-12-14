"""Run the production buffered-audio pacer against a fake clock."""
from pathlib import Path
import subprocess
import tempfile

source = (Path(__file__).resolve().parents[1] / 'source/carplay_services.m').read_text()
struct_end = source.index('} carplay_audio_stream_t;') + len('} carplay_audio_stream_t;')
struct = source[source.rindex('typedef struct {', 0, struct_end):struct_end]
rate_start = source.index('static double audio_sample_rate(uint64_t formatMask) {')
rate = source[rate_start:source.index('\n}\n', rate_start) + 3]
pacer = source[source.index('#define BUFFERED_AHEAD_SECONDS'):source.index('/* END buffered pacing */')]

harness = r'''
#include <stdint.h>
#include <stdbool.h>
#include <pthread.h>
#include <assert.h>
#include <stdio.h>
''' + struct + r'''
static pthread_mutex_t g_audio_control_lock = PTHREAD_MUTEX_INITIALIZER;
static carplay_audio_stream_t stream;
static uint64_t now = 1;
static int sleeps, stopAfter;
static uint64_t monotonic_nanos_now(void) { return now; }
static int usleep(unsigned us) {
    now += us * 1000ULL;
    if (++sleeps == stopAfter) stream.running = 0;
    return 0;
}
''' + rate + pacer + r'''
#define SECOND 1000000000ULL
/* Forward packets until the pacer makes the reader wait. */
static double fill(void) {
    double before = stream.forwardedFrames;
    for (;;) {
        sleeps = 0; stopAfter = 1; stream.running = 1;
        audio_pacer_wait(&stream, 1);
        stopAfter = 0;
        if (sleeps) break;
        stream.forwardedFrames += stream.framesPerPacket;
    }
    stream.running = 1;
    return (stream.forwardedFrames - before) / 44100.0;
}
static bool about(double value, double want) { return value > want - 0.05 && value < want + 0.05; }

int main(void) {
    stream.formatMask = 0x00400000ULL; /* AAC-LC 44.1 kHz */
    stream.framesPerPacket = 1024;
    stream.generation = 1;

    /* Before play: three seconds go through, the rest waits. */
    assert(about(fill(), 3.0));
    now += 60 * SECOND;
    assert(fill() == 0);

    /* Playing: as much goes through as was played. */
    audio_pacer_set_playing(&stream, true);
    now += 10 * SECOND;
    assert(about(fill(), 10.0));
    audio_pacer_set_playing(&stream, true); /* a repeated play keeps the count */
    now += 2 * SECOND;
    assert(about(fill(), 2.0));

    /* Paused: time passing lets nothing more through. */
    audio_pacer_set_playing(&stream, false);
    now += 60 * SECOND;
    assert(about(fill(), 0));

    /* Skip: old packets are read right away, then the new song gets its own three seconds. */
    stream.flushPending = true;
    audio_pacer_reset(&stream);
    stream.forwardedFrames = 100 * 44100;
    sleeps = 0;
    audio_pacer_wait(&stream, 1);
    assert(sleeps == 0);
    stream.flushPending = false;
    audio_pacer_reset(&stream);
    assert(about(fill(), 3.0));

    /* A waiting reader leaves when the stream is replaced. */
    sleeps = 0;
    audio_pacer_wait(&stream, 2);
    assert(sleeps == 0);
    puts("PASS: buffered audio stays three seconds ahead through play, pause and skip");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as d:
    c = Path(d) / 't.c'
    c.write_text(harness)
    subprocess.run(['cc', '-Wall', '-Wno-unused-function', '-fsanitize=address,undefined', '-o', str(Path(d) / 't'), str(c), '-lpthread'], check=True)
    subprocess.run([str(Path(d) / 't')], check=True)
