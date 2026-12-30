import json, math, pathlib, struct, sys

def read_wav(path):
    b = pathlib.Path(path).read_bytes()
    assert b[:4] == b'RIFF' and b[8:12] == b'WAVE'
    pos = 12; fmt = None; data = None
    while pos + 8 <= len(b):
        cid = b[pos:pos+4]; n = struct.unpack_from('<I', b, pos+4)[0]; pos += 8
        if cid == b'fmt ': fmt = struct.unpack_from('<HHIIHH', b, pos)
        if cid == b'data': data = b[pos:pos+n]
        pos += n + (n & 1)
    tag, ch, rate, _, _, bits = fmt
    if tag == 1 and bits == 16:
        vals = [x/32768.0 for x in struct.unpack('<%dh' % (len(data)//2), data)]
    elif tag == 3 and bits == 32:
        vals = list(struct.unpack('<%df' % (len(data)//4), data))
    else:
        raise SystemExit('unsupported fmt %s' % (fmt,))
    frames = [vals[i*ch:(i+1)*ch] for i in range(len(vals)//ch)]
    return tag, ch, rate, bits, frames

def main(path, freq=1000.0, gain=0.5, skip=4000, expect_frames=96000):
    tag, ch, rate, bits, frames = read_wav(path)
    n = len(frames)
    flat = [x for fr in frames for x in fr]
    bad = sum(not math.isfinite(x) for x in flat)
    peak = max(abs(x) for x in flat)
    mean = sum(flat)/len(flat)
    # LSQ fit with phase: measured = A*sin(w t) + B*cos(w t), over every
    # channel observation. A block/phase offset shows up as B; the promptgain
    # CLAP's fixed gain is the amplitude sqrt(A^2+B^2).
    a, b = skip, n - 200
    sc = xs = xc = ms = mc = 0.0
    cnt = 0
    for i in range(a, b):
        s = math.sin(2*math.pi*freq*i/rate)
        c0 = math.cos(2*math.pi*freq*i/rate)
        for ch_i in range(ch):
            x = frames[i][ch_i]
            ms += s*s; mc += c0*c0; sc += s*c0
            xs += x*s; xc += x*c0; cnt += 1
    det = ms*mc - sc*sc
    A = (mc*xs - sc*xc)/det
    B = (ms*xc - sc*xs)/det
    amp = math.hypot(A, B)
    phase = math.atan2(B, A)
    mse = 0.0
    for i in range(a, b):
        s = math.sin(2*math.pi*freq*i/rate)
        c0 = math.cos(2*math.pi*freq*i/rate)
        for ch_i in range(ch):
            d = frames[i][ch_i] - (A*s + B*c0)
            mse += d*d
    res = {'file': path, 'fmt_tag': tag, 'bits': bits, 'rate': rate, 'channels': ch,
           'frames': n, 'nonfinite': bad, 'peak': peak, 'dc_mean': mean,
           'steady_gain_fit': amp, 'steady_phase_rad': phase,
           'steady_offset_samples': phase/(2*math.pi*freq)*rate,
           'steady_max_abs_residual': math.sqrt(mse/cnt), 'expected_gain': gain}
    res['checks'] = {
        'frames': n == expect_frames,
        'finite': bad == 0,
        'gain_is_clap_gain': abs(amp - gain) < 0.01,
        'quiet_residual': res['steady_max_abs_residual'] < 0.02,
        'dc_small': abs(mean) < 0.001,
    }
    res['pass'] = all(res['checks'].values())
    print(json.dumps(res, indent=1))
    return 0 if res['pass'] else 1

if __name__ == '__main__':
    args = [float(x) for x in sys.argv[2:]]
    freq, gain, skip, expect_frames = (args + [1000.0, 0.5, 4000, 96000])[:4]
    sys.exit(main(sys.argv[1], freq, gain, int(skip), int(expect_frames)))
