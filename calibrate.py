#!/usr/bin/env python3
"""Calibrate an ADS7846 / XPT2046 resistive touchscreen under Wayland (libinput).

Shows nine crosses full screen, reads the raw touch values as you tap them, fits
a libinput calibration matrix and writes it to a udev rule. Reboot afterwards.

    python3 calibrate.py              # tap, fit, write the rule (asks for sudo)
    python3 calibrate.py --dry-run    # tap and fit, only print the rule
"""
import argparse
import fcntl
import glob
import os
import select
import statistics
import struct
import subprocess
import sys
import tempfile

DEVICE_NAME = 'ADS7846 Touchscreen'
RULE_PATH = '/etc/udev/rules.d/99-mhs35-touch.rules'
# fractions of the screen: corners first, then centre, then edge midpoints
SPOTS = [(1, 1), (11, 1), (11, 7), (1, 7), (6, 4), (6, 1), (11, 4), (6, 7), (1, 4)]
TARGETS = [(x / 12, y / 8) for x, y in SPOTS]
EVENT = 'llHHi'
EV_SYN, EV_KEY, EV_ABS, BTN_TOUCH = 0, 1, 3, 330
MAX_ERROR_PX = 15


def solve(rows, values):
    """Least squares by the normal equations (no numpy on a fresh Pi)."""
    n = len(rows[0])
    m = [[sum(r[i] * r[j] for r in rows) for j in range(n)] +
         [sum(r[i] * v for r, v in zip(rows, values))] for i in range(n)]
    for i in range(n):
        pivot = max(range(i, n), key=lambda k: abs(m[k][i]))
        m[i], m[pivot] = m[pivot], m[i]
        if abs(m[i][i]) < 1e-9:
            raise ValueError('the taps do not span the screen')
        for k in range(n):
            if k != i:
                f = m[k][i] / m[i][i]
                m[k] = [a - f * b for a, b in zip(m[k], m[i])]
    return [m[i][n] / m[i][i] for i in range(n)]


def fit(raw, targets, axis_max, size):
    """raw: [(x, y)] device units; targets: [(x, y)] as fractions of the screen.
    Returns the six matrix values and the error of each point in pixels."""
    rows = [[x / axis_max[0], y / axis_max[1], 1.0] for x, y in raw]
    mx = solve(rows, [t[0] for t in targets])
    my = solve(rows, [t[1] for t in targets])
    errors = []
    for row, (tx, ty) in zip(rows, targets):
        dx = (sum(a * b for a, b in zip(mx, row)) - tx) * size[0]
        dy = (sum(a * b for a, b in zip(my, row)) - ty) * size[1]
        errors.append((dx * dx + dy * dy) ** 0.5)
    return mx + my, errors


def rule(matrix, name=DEVICE_NAME):
    return ('ACTION=="add|change", KERNEL=="event*", ATTRS{name}=="%s", '
            'ENV{LIBINPUT_CALIBRATION_MATRIX}="%s"\n'
            % (name, ' '.join('%.4f' % v for v in matrix)))


def find_device(name):
    for path in glob.glob('/sys/class/input/event*/device/name'):
        with open(path) as f:
            if f.read().strip() == name:
                return '/dev/input/' + path.split('/')[4]
    sys.exit('No input device called "%s". Is the display overlay loaded?' % name)


def axis_maximum(fd, axis):
    # EVIOCGABS(axis) -> struct input_absinfo: value, min, max, fuzz, flat, resolution
    info = fcntl.ioctl(fd, 0x80184540 + axis, bytes(24))
    return struct.unpack('6i', info)[2]


def desktop_environment():
    """Let the script be started over SSH: borrow the desktop session's display."""
    os.environ.setdefault('XDG_RUNTIME_DIR', '/run/user/%d' % os.getuid())
    if os.environ.get('DISPLAY'):
        return
    os.environ['DISPLAY'] = ':0'
    for path in glob.glob('/proc/[0-9]*/environ'):
        try:
            with open(path, 'rb') as f:
                for item in f.read().split(b'\0'):
                    if item.startswith(b'XAUTHORITY='):
                        os.environ['XAUTHORITY'] = os.path.expanduser(item[11:].decode())
                        return
        except OSError:
            continue


def collect(fd):
    """Show the targets; return (raw points, screen size)."""
    import tkinter as tk
    root = tk.Tk()
    root.attributes('-fullscreen', True)
    root.attributes('-topmost', True)
    canvas = tk.Canvas(root, bg='black', highlightthickness=0, cursor='none')
    canvas.pack(fill='both', expand=True)
    got, st = [], {'x': 0, 'y': 0, 'samples': [], 'down': False, 'size': None}

    def draw():
        w, h = st['size']
        fx, fy = TARGETS[len(got)]
        x, y = fx * w, fy * h
        canvas.delete('all')
        canvas.create_line(x - 18, y, x + 18, y, fill='white', width=2)
        canvas.create_line(x, y - 18, x, y + 18, fill='white', width=2)
        canvas.create_oval(x - 7, y - 7, x + 7, y + 7, outline='red', width=2)
        canvas.create_text(w / 2, h * 0.31, fill='white', font=('Sans', 14),
                           text='Tap the cross  %d/%d' % (len(got) + 1, len(TARGETS)))

    def poll():
        size = struct.calcsize(EVENT)
        while select.select([fd], [], [], 0)[0]:
            _, _, kind, code, value = struct.unpack(EVENT, os.read(fd, size))
            if kind == EV_ABS and code == 0:
                st['x'] = value
            elif kind == EV_ABS and code == 1:
                st['y'] = value
            elif kind == EV_KEY and code == BTN_TOUCH:
                st['down'] = bool(value)
                if value:
                    st['samples'] = []
                elif len(st['samples']) > 5:           # ignore brushes
                    got.append(tuple(statistics.median(s[i] for s in st['samples'])
                                     for i in (0, 1)))
                    if len(got) == len(TARGETS):
                        root.destroy()
                        return
                    draw()
            elif kind == EV_SYN and st['down']:
                st['samples'].append((st['x'], st['y']))
        root.after(20, poll)

    def start(tries=0):
        w, h = canvas.winfo_width(), canvas.winfo_height()
        if (w, h) != (root.winfo_screenwidth(), root.winfo_screenheight()):
            if tries > 20:
                print('The window did not go full screen (%dx%d).' % (w, h))
                root.destroy()
                return
            root.attributes('-fullscreen', True)
            root.after(500, start, tries + 1)
            return
        st['size'] = (w, h)
        while select.select([fd], [], [], 0)[0]:       # drop touches made before now
            os.read(fd, struct.calcsize(EVENT))
        draw()
        poll()

    root.after(1000, start)
    root.after(180000, root.destroy)                    # give up after three minutes
    root.mainloop()
    return got, st['size']


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--dry-run', action='store_true', help='print the rule, write nothing')
    parser.add_argument('--device-name', default=DEVICE_NAME)
    args = parser.parse_args()

    path = find_device(args.device_name)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except PermissionError:
        sys.exit('Cannot read %s. Add yourself to the "input" group and log in again.' % path)
    axis_max = (axis_maximum(fd, 0), axis_maximum(fd, 1))
    desktop_environment()
    raw, size = collect(fd)
    if len(raw) < len(TARGETS):
        sys.exit('Stopped after %d of %d taps; nothing changed.' % (len(raw), len(TARGETS)))

    try:
        matrix, errors = fit(raw, TARGETS, axis_max, size)
    except ValueError as e:
        sys.exit('Could not fit: %s. Run it again.' % e)
    print('Fit error: mean %.1f px, worst %.1f px'
          % (sum(errors) / len(errors), max(errors)))
    if max(errors) > MAX_ERROR_PX:
        sys.exit('That is too large, so at least one tap probably missed. Run it again.')
    text = rule(matrix, args.device_name)
    print(text, end='')
    if args.dry_run:
        return
    with tempfile.NamedTemporaryFile('w', suffix='.rules') as f:
        f.write(text)
        f.flush()
        subprocess.run(['sudo', 'install', '-m644', f.name, RULE_PATH], check=True)
    print('Written to %s. Reboot to apply it.' % RULE_PATH)


if __name__ == '__main__':
    main()
