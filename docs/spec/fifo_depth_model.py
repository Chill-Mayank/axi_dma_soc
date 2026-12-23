#!/usr/bin/env python3
# ============================================================
# File : docs/spec/fifo_depth_model.py
# What : How deep must the DMA's FIFO be so that it never hangs?
#        A small model of the two rules in the spec (no RTL):
#          R6: ask for a read burst only if ALL of it fits
#          R7: start a write burst only if ALL of it is there
#        If neither side can move, the copy hangs forever.
# Use  : python3 docs/spec/fifo_depth_model.py
#        (log of this run: docs/results/step4_fifo_depth_model.txt)
# ============================================================
MAX_BURST = 16             # beats (soc_pkg: MAX_BURST_BEATS)
PAGE      = 1024           # beats of 4 bytes in 4KB


def cut(start, beats):
    """Burst lengths of a copy. start = beat position in its 4KB page."""
    out = []
    while beats:
        n = min(MAX_BURST, PAGE - start % PAGE, beats)
        out.append(n)
        start += n
        beats -= n
    return out


def hangs(depth, src, dst, beats):
    """True if a copy gets stuck with a FIFO of this depth."""
    reads, writes = cut(src, beats), cut(dst, beats)
    held = 0                                       # beats in the FIFO
    while reads or writes:
        moved = False
        if reads and depth - held >= reads[0]:     # R6: room for the whole burst
            held += reads.pop(0)
            moved = True
        if writes and held >= writes[0]:           # R7: the whole burst is here
            held -= writes.pop(0)
            moved = True
        if not moved:
            return True
    return False


if __name__ == "__main__":
    print("Copies of 64 beats. Source and destination each start 0 to 15 beats")
    print("before a 4KB line: 16 x 16 = 256 start pairs for every FIFO depth.")
    for depth in range(16, 34):
        n = sum(hangs(depth, PAGE - i, PAGE - j, 64)
                for i in range(16) for j in range(16))
        print("  depth %2d: %3d of 256 start pairs hang" % (depth, n))

    print("Wider search: 0 to 63 beats before the line, 10 lengths, 40960 copies.")
    for depth in (30, 31, 32):
        n = sum(hangs(depth, PAGE - i, PAGE - j, beats)
                for i in range(64) for j in range(64)
                for beats in (1, 5, 16, 17, 31, 32, 33, 64, 100, 129))
        print("  depth %2d: %4d copies hang" % (depth, n))
