"""Standalone supervised PTK position-command bench; no torque/angle feedback."""
import argparse
import csv
import math
import signal
import time
from pathlib import Path


def pulse(mode, elapsed, center, amplitude, period):
    phase = (elapsed / period) % 1
    # Both start at center; sweep is a triangle, sine is a smooth oscillation.
    wave = math.sin(2 * math.pi * phase) if mode == 'sine' else 2 / math.pi * math.asin(math.sin(2 * math.pi * phase))
    return center + amplitude * wave


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--hardware-dir', type=Path, required=True)
    p.add_argument('--mode', choices=['sweep', 'sine'], default='sweep')
    p.add_argument('--channels', type=int, nargs='+', default=[0])
    p.add_argument('--specimens', nargs='+', required=True)
    p.add_argument('--voltage', type=float, choices=[5.0, 7.4], default=5.0)
    p.add_argument('--center-us', type=float, default=1520)
    p.add_argument('--amplitude-us', type=float, default=30)
    p.add_argument('--period', type=float, default=4)
    p.add_argument('--seconds', type=float, default=10)
    p.add_argument('--frequency', type=int, choices=[50, 333], default=333)
    p.add_argument('--log', type=Path, required=True)
    p.add_argument('--execute', action='store_true', help='Otherwise validate and print plan without opening I2C')
    a = p.parse_args()
    numeric = [a.center_us, a.amplitude_us, a.period, a.seconds]
    if not all(math.isfinite(v) for v in numeric):
        p.error('All numeric values must be finite')
    if not (0 < a.amplitude_us <= 200 and 0.4 <= a.period <= 60 and 0 < a.seconds <= 600):
        p.error('Require amplitude (0,200] us, period [0.4,60] s, duration (0,600] s')
    if not (1300 <= a.center_us - a.amplitude_us and a.center_us + a.amplitude_us <= 1700):
        p.error('This initial bench restricts the entire command to 1300..1700 us')
    if len(a.channels) not in (1, 2) or len(set(a.channels)) != len(a.channels) or any(c not in range(16) for c in a.channels):
        p.error('Choose one or two distinct channels in 0..15')
    if len(a.specimens) != len(a.channels):
        p.error('One specimen ID is required per channel')
    with (a.hardware_dir / 'i2c.csv').open(encoding='utf-8-sig', newline='') as f:
        rows = [r for r in csv.DictReader(f) if r['name'] == 'servo_bench']
    if len(rows) != 1:
        p.error('i2c.csv must have exactly one servo_bench row')
    r = rows[0]
    if not r['bus'].isdigit() or r['dev'] != '/dev/i2c-' + r['bus'] or r['sim'] != 'false':
        p.error('Set verified numeric bus, matching /dev/i2c-N and sim=false in CSV')
    address = int(r['address'], 0)
    if not 0x40 <= address <= 0x77:
        p.error('Expected PCA9685 address in 0x40..0x77')
    print(f'{a.mode}: channels={a.channels}, specimens={a.specimens}, {a.voltage} V (operator supplied), '
          f'{a.center_us} +/- {a.amplitude_us} us, period={a.period}s, duration={a.seconds}s, '
          f'PWM={a.frequency}Hz, {r["dev"]}@{address:#x}; second channel inverted')
    if not a.execute:
        print('Plan only. No I2C access. Add --execute after checking wiring and power cutoff.')
        return
    from adafruit_extended_bus import ExtendedI2C
    from adafruit_pca9685 import PCA9685
    stop = False

    def request_stop(*_):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    # Exclusive creation avoids overwriting evidence; dedicated PCA board only.
    with a.log.open('x', newline='', encoding='utf-8') as f:
        out = csv.writer(f)
        out.writerow(['elapsed_s', 'channel', 'specimen', 'supply_v_declared', 'command_us', 'pwm_hz_actual'])
        bus = ExtendedI2C(int(r['bus']))
        device = None
        try:
            device = PCA9685(bus, address=address)
            for c in device.channels:
                c.duty_cycle = 0
            device.frequency = a.frequency
            actual_hz = device.frequency
            start = time.monotonic()
            tick = 0
            while not stop:
                elapsed = time.monotonic() - start
                if elapsed >= a.seconds:
                    break
                if elapsed - tick * 0.01 > 0.1:
                    raise RuntimeError('Scheduling delay >100ms; stop and check host load')
                for i, channel in enumerate(a.channels):
                    us = pulse(a.mode, elapsed, a.center_us, a.amplitude_us * (-1 if i else 1), a.period)
                    device.channels[channel].duty_cycle = round(us * actual_hz * 65535 / 1_000_000)
                    out.writerow([f'{elapsed:.4f}', channel, a.specimens[i], a.voltage, f'{us:.2f}', actual_hz])
                f.flush()
                tick = int(elapsed / 0.01) + 1
                time.sleep(max(0, start + tick * 0.01 - time.monotonic()))
        finally:
            try:
                if device is not None:
                    for c in device.channels:
                        c.duty_cycle = 0
                    device.deinit()
            finally:
                bus.deinit()
                print('PWM stop attempted. Cut servo V+ physically; software is not an emergency cutoff.')


if __name__ == '__main__':
    main()
