"""Feed the production iAP2 and screen-stream code lengths that don't match
what was sent, under AddressSanitizer."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
bt = (root / 'source/carplay_bt.m').read_text()
services = (root / 'source/carplay_services.m').read_text()


def between(source, start, end):
    at = source.index(start)
    return source[at:source.index(end, at)]


link_packet = between(bt, 'if((ctrl&0x40)&&session!=0&&sz>10) {', 'if(ctrl==0x40) return;')
challenge = between(bt, 'case 0xAA02: {', 'case 0xAA04:')
read_body = between(services, 'uint32_t bodySize = header[0]', 'uint64_t messageArrivalNanos')

harness = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int signedBytes;
static void send_ack(void) {}
static void send_auth_response(uint8_t *c, int n) {
    unsigned sum = 0;
    for (int i = 0; i < n; i++) sum += c[i];
    signedBytes = n;
    printf("signed %d bytes (%u)\n", n, sum);
}
static void handle_ctrl_msg(uint16_t msg_id, uint8_t *params, int plen) {
    switch (msg_id) {
    ''' + challenge + r'''
    }
}
static void link_packet(uint8_t *pkt, uint16_t sz) {
    uint8_t ctrl = pkt[4], session = pkt[7];
    ''' + link_packet + r'''
}
/* A RequestAuthChallenge with 32 real challenge bytes and the given lengths. */
static int challenge(uint16_t mlen, uint16_t plen) {
    const uint16_t sz = 9 + 6 + 4 + 32 + 1;
    uint8_t *pkt = calloc(1, sz), *m = pkt + 9;
    pkt[4] = 0x40; pkt[7] = 1;
    m[0] = m[1] = 0x40; m[2] = mlen >> 8; m[3] = mlen; m[4] = 0xAA; m[5] = 0x02;
    m[6] = plen >> 8; m[7] = plen;
    signedBytes = 0;
    link_packet(pkt, sz);
    free(pkt);
    return signedBytes;
}

static bool screen_read_exact(int fd, uint8_t *buf, size_t len, const char *phase) {
    (void)fd; (void)phase;
    memset(buf, 0xAB, len);
    return true;
}
static uint8_t *body;
static size_t bodyAlloc;
static bool frame(uint32_t size) {
    int clientFd = 0;
    uint8_t header[128] = { size, size >> 8, size >> 16, size >> 24 };
    while (1) {
        ''' + read_body + r'''
        (void)opcode;
        return true;
    }
    return false;
}

int main(void) {
    assert(challenge(42, 36) == 32);
    assert(challenge(1034, 1028) == 0); /* message longer than the packet */
    assert(challenge(42, 1028) == 0);   /* challenge longer than the message */
    assert(challenge(3, 36) == 0);      /* shorter than its own header */

    assert(frame(1000) && frame(200000) && frame(0));
    assert(!frame(0xFFFFFFFF)); /* + 4096 wraps to a 4095 byte buffer */
    assert(frame(1000));
    free(body);
    return 0;
}
'''

with tempfile.TemporaryDirectory() as directory:
    c = Path(directory) / 'lengths.c'
    c.write_text(harness)
    subprocess.run(['cc', '-std=gnu11', '-g', '-fsanitize=address', str(c), '-o', f'{directory}/lengths'],
                   check=True)
    subprocess.run([f'{directory}/lengths'], check=True, stdout=subprocess.DEVNULL)
print('PASS: lengths that run past the Bluetooth packet or wrap the video buffer are refused')
