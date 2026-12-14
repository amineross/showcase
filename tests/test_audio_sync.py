"""Run the production audio start timing against a fake clock."""
from pathlib import Path
import subprocess
import tempfile

source = (Path(__file__).resolve().parents[1] / 'source/Showcase.m').read_text()

def body(signature):
    start = source.index(signature) + len(signature)
    return source[start:source.index('\n}\n', start) + 3]

harness = r'''
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
#include <stdio.h>
typedef bool BOOL;
typedef uint32_t UInt32;
typedef int OSStatus;
typedef struct { uint64_t mHostTime; uint32_t mFlags; } AudioTimeStamp;
#define YES true
#define NO false
#define noErr 0
#define kAudioTimeStampHostTimeValid 2
static void ip_log(const char *format, ...) {}
#define MS 24000ULL /* 24 MHz host clock */

static int _audioQueue;
static uint32_t _streamType = 102, _latencyMs = 1000, _firstTimestamp;
static double _sampleRate = 48000, _sendClockTicks;
static uint64_t _startHostTicks, now = 1000000 * MS, startedAt;
static unsigned long _queuedPackets;
static BOOL _started, _paused, _haveSendClock;

static uint64_t mach_absolute_time(void) { return now; }
static double carplay_host_ticks_per_second(void) { return 24e6; }
static uint64_t carplay_audio_output_latency_ticks(void) { return 30 * MS; }
static int AudioQueuePrime(int queue, UInt32 frames, UInt32 *prepared) { return 0; }
static int AudioQueueStart(int queue, const AudioTimeStamp *at) {
    startedAt = at ? at->mHostTime : 0;
    return 0;
}
static void trackSendClock(uint32_t timestamp, uint64_t arrivalTicks) {
''' + body('- (void)trackSendClock:(uint32_t)timestamp arrival:(uint64_t)arrivalTicks {') + r'''
static void startQueue(void) {
''' + body('- (void)startQueue {') + r'''
static bool about(uint64_t value, uint64_t want) { return value + MS / 10 > want && value < want + MS / 10; }

int main(void) {
    /* First packet is 300 ms late, the next ones came quicker. The sound has
     * to be heard one second after the first one was sent, not arrived. */
    uint64_t sent = now;
    trackSendClock(0xfffffe00, sent + 300 * MS);               /* timestamp wraps */
    assert(about(_startHostTicks, sent + 1300 * MS));
    trackSendClock(0xfffffe00 + 4800, sent + (100 + 5) * MS);  /* 100 ms later, 5 ms on the way */
    assert(about(_startHostTicks, sent + 1005 * MS));
    trackSendClock(0xfffffe00 + 9600, sent + (200 + 90) * MS); /* a slow one changes nothing */
    assert(about(_startHostTicks, sent + 1005 * MS));

    /* The queue starts early by the output latency so it's heard on time. */
    now = sent + 400 * MS;
    startQueue();
    assert(about(startedAt, sent + 975 * MS));
    assert(_started && !_paused && _startHostTicks == 0);

    /* Too late to make it: start right away. */
    _startHostTicks = now + 20 * MS;
    startedAt = 1;
    startQueue();
    assert(startedAt == 0);
    puts("PASS: audio is heard when the sender was told it would be");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as d:
    c = Path(d) / 't.c'
    c.write_text(harness)
    subprocess.run(['cc', '-Wall', '-fsanitize=address,undefined', '-o', str(Path(d) / 't'), str(c)], check=True)
    subprocess.run([str(Path(d) / 't')], check=True)
