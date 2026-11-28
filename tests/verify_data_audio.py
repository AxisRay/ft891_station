"""Explicit hardware check: compare DATA OUT audio with rig AF gain 78 and 0.

Temporarily stops the panel's CAT owner; restores it and the capture AGC.
Leaves the rig AF gain at zero. Run on the host with Docker/ALSA access.
"""
import array
import json
import math
import pathlib
import subprocess
import time
import wave

ROOT = pathlib.Path(__file__).resolve().parents[1]
SERIAL_CODE = '''import serial,sys
s=serial.Serial(port=None,baudrate=38400,timeout=.3,write_timeout=.5,stopbits=serial.STOPBITS_TWO,exclusive=True)
s.port='/dev/radio-cat';s.dtr=False;s.rts=False;s.open()
for line in sys.stdin:
    cmd=line.strip()
    if cmd not in ('AG0;','AG0078;','AG0000;','TX;'): continue
    s.reset_input_buffer();s.write(cmd.encode());s.flush()
    if cmd in ('AG0;','TX;'):
        print(s.read_until(b';').decode(errors='replace').strip(),flush=True)
    else: print('SENT '+cmd,flush=True)
s.close()
'''


def main():
    ports = list(pathlib.Path('/dev/serial/by-id').glob('*CP2105*if00*'))
    if len(ports) != 1:
        raise RuntimeError('Enhanced CAT port not unique')
    port = ports[0].resolve()
    out = pathlib.Path('/tmp/ft891-data-audio-check')
    out.mkdir(exist_ok=True)
    compose = ['docker', 'compose', '-f', 'compose.yaml', '-f', 'compose.hardware.yaml']
    proc = None
    stopped = False
    agc_changed = False
    mixer = subprocess.check_output(['amixer', '-c', '3', 'sget', 'Auto Gain Control'], text=True)
    original_agc = 'on' if '[on]' in mixer else 'off'
    try:
        subprocess.run(compose + ['stop', 'radio'], cwd=ROOT, check=True)
        stopped = True
        proc = subprocess.Popen([
            'docker', 'run', '--rm', '-i', '--network', 'none',
            '--group-add', str(port.stat().st_gid), '--device', str(port) + ':/dev/radio-cat',
            'radio-panel:local', 'python', '-u', '-c', SERIAL_CODE,
        ], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

        def cat(command):
            proc.stdin.write(command + '\n')
            proc.stdin.flush()
            result = proc.stdout.readline().strip()
            print('CAT', command, result, flush=True)
            if not result:
                raise RuntimeError('CAT worker stopped')
            return result

        if cat('TX;') != 'TX0;':
            raise RuntimeError('Not confirmed RX; stopped')
        print('initial_AF', cat('AG0;'), flush=True)
        subprocess.run(['amixer', '-c', '3', 'sset', 'Auto Gain Control', 'off'],
                       check=True, stdout=subprocess.DEVNULL)
        agc_changed = True
        results = []
        for index, gain in enumerate((78, 0, 78, 0), 1):
            command = f'AG0{gain:03d};'
            cat(command)
            time.sleep(.4)
            if cat('AG0;') != command:
                raise RuntimeError('AF gain readback mismatch')
            path = out / f'af_{gain}_{index}.wav'
            subprocess.run(['arecord', '-q', '-D', 'plughw:CARD=Device,DEV=0',
                            '-f', 'S16_LE', '-r', '48000', '-c', '1', '-d', '6', str(path)], check=True)
            with wave.open(str(path), 'rb') as wav:
                samples = array.array('h', wav.readframes(wav.getnframes()))
            mean = sum(samples) / len(samples)
            rms = math.sqrt(sum((v - mean)**2 for v in samples) / len(samples))
            peak = max(abs(v) for v in samples)
            result = dict(gain=gain, rms_dbfs=round(20 * math.log10(max(rms, 1e-9) / 32768), 2),
                          peak_dbfs=round(20 * math.log10(max(peak, 1) / 32768), 2),
                          clip_percent=round(100 * sum(abs(v) >= 32760 for v in samples) / len(samples), 3),
                          path=str(path))
            results.append(result)
            print('RECORDING', json.dumps(result), flush=True)
        (out / 'results.json').write_text(json.dumps(results, indent=2))
    finally:
        try:
            if proc is not None:
                try:
                    proc.stdin.write('AG0000;\nAG0;\n')
                    proc.stdin.flush()
                    print('FINAL', proc.stdout.readline().strip(), proc.stdout.readline().strip(), flush=True)
                except Exception as error:
                    print('FINAL_MUTE_ERROR', error, flush=True)
                try:
                    proc.stdin.close()
                except BrokenPipeError:
                    pass
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=5)
        finally:
            try:
                if agc_changed:
                    subprocess.run(['amixer', '-c', '3', 'sset', 'Auto Gain Control', original_agc],
                                   check=True, stdout=subprocess.DEVNULL)
            finally:
                if stopped:
                    subprocess.run(compose + ['start', 'radio'], cwd=ROOT, check=True)


if __name__ == '__main__':
    main()
