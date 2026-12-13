"""Composite full-canvas straight RGBA frames over a clean, zero-based edit."""
import argparse
import json
import math
import os
import shutil
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

from PIL import Image


def probe(path):
    return json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(path)]))['streams']


def export(base, overlays, start, fps, output):
    if output.exists():
        raise ValueError(f'Output already exists: {output}')
    if output.suffix.lower() != '.mp4' or not math.isfinite(start) or start < 0 or fps <= 0:
        raise ValueError('Supply a new .mp4 destination, a nonnegative start and a positive frame rate.')
    files = sorted(overlays.glob('f[0-9][0-9][0-9][0-9][0-9][0-9].png'))
    if not files or any(p.name != f'f{i:06d}.png' for i, p in enumerate(files)):
        raise ValueError('Expected a consecutive RGBA sequence starting at f000000.png.')
    with Image.open(files[0]) as first:
        w, h = first.size
        if first.mode != 'RGBA' or w % 2 or h % 2:
            raise ValueError('Use an even-sized full-canvas RGBA overlay.')
    streams = probe(base)
    video = next(s for s in streams if s['codec_type'] == 'video' and not s.get('disposition', {}).get('attached_pic'))
    rotation = next((s['rotation'] for s in video.get('side_data_list', []) if 'rotation' in s), 0)
    width, height = video['width'], video['height']
    sar = Fraction(video.get('sample_aspect_ratio','1:1').replace(':','/')) if video.get('sample_aspect_ratio') not in (None,'N/A','0:1') else Fraction(1)
    display_aspect = width * sar / height
    if round(rotation) % 180 == 90:
        display_aspect = 1 / display_aspect
    if abs(float(display_aspect) / (w/h) - 1) > .01:
        raise ValueError('Base display aspect and overlay aspect differ; align the edit canvas first.')
    if abs(float(video.get('start_time') or 0)) > 0.01:
        raise ValueError('Use a zero-based edit with the intended audio sync.')
    offset = round(start*fps)
    if abs(start*fps - offset) > .003:
        raise ValueError('Align --start to a frame of the edited timeline.')
    length = video.get('duration')
    if length and (offset + len(files) - .9999) / float(fps) > float(length) + .001:
        raise ValueError('Overlay extends past the edited picture.')
    transfer = video.get('color_transfer', 'unknown')
    prim = video.get('color_primaries','unknown')
    hdr = (transfer == 'arib-std-b67' and prim == 'bt2020')
    if not hdr and (transfer not in ('bt709','unknown','iec61966-2-1') or prim not in ('bt709','unknown')):
        raise ValueError('Use a Rec.709 edit or a tagged Rec.2020 HLG base for this exporter.')
    # Both inputs now have one shared time base. Delaying PNG timestamps keeps the original intro intact.
    rate = str(fps)
    bg = f'[0:{video["index"]}]fps={rate},scale={w}:{h}:flags=lanczos,setsar=1'
    fg = f'[1:v]settb=expr=1/({rate}),setpts=PTS+{offset}'
    if hdr:
        bg += ',sidedata=mode=delete:type=DOVI_RPU_BUFFER,sidedata=mode=delete:type=DOVI_METADATA,format=yuv444p10le[b]'
        fg += ',format=gbrap16le,zscale=pin=bt709:tin=iec61966-2-1:min=gbr:rin=full:p=bt2020:t=arib-std-b67:m=bt2020nc:r=limited:npl=203,format=yuva444p10le[f]'
        pix, fmt = 'yuv420p10le', 'yuv444p10'
        tags = ['bt2020','arib-std-b67','bt2020nc']
        codec = ['-c:v','libx265','-tag:v','hvc1','-crf','18','-preset','fast','-x265-params','log-level=error']
    else:
        bg += ',format=yuv444p[b]'
        fg += ',format=gbrap,zscale=min=gbr:rin=full:m=bt709:r=limited,format=yuva444p[f]'
        pix, fmt = 'yuv420p', 'yuv444'
        tags = ['bt709', 'iec61966-2-1' if transfer=='iec61966-2-1' else 'bt709', 'bt709']
        codec = ['-c:v','libx264','-preset','fast','-crf','17']
    graph = ';'.join([bg,fg,f'[b][f]overlay=format={fmt}:alpha=straight:eof_action=pass:repeatlast=0,format={pix}[v]'])
    audio = next((s for s in streams if s['codec_type']=='audio' and s.get('disposition',{}).get('default')),None)
    if audio is None:
        audio = next((s for s in streams if s['codec_type']=='audio'),None)
    audio_args = [] if audio is None else ['-map',f'0:{audio["index"]}']
    if audio:
        audio_args += ['-c:a','copy'] if audio['codec_name']=='aac' else ['-c:a','aac','-b:a','256k']
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as scratch:
        staged = Path(scratch)/'composited.mp4'
        cmd = ['ffmpeg','-hide_banner','-v','error','-nostdin','-i',str(base),'-framerate',rate,
               '-start_number','0','-i',str(overlays/'f%06d.png'),'-filter_complex',graph,'-map','[v]',
               *audio_args,*codec,'-pix_fmt',pix,'-color_range','tv','-color_primaries',tags[0],
               '-color_trc',tags[1],'-colorspace',tags[2],'-map_metadata','-1','-map_chapters','-1',
               '-movflags','+faststart',str(staged)]
        subprocess.run(cmd,check=True)
        v = next(s for s in probe(staged) if s['codec_type']=='video')
        if int(v['nb_frames']) < offset + len(files):
            raise ValueError('Result did not cover the entire effect interval.')
        # Reserve the final name before atomically promoting the fully encoded file.
        with output.open('xb'):
            pass
        try:
            os.replace(staged,output)
        except OSError:
            output.unlink(missing_ok=True)
            raise


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base',required=True,type=Path)
    p.add_argument('--overlays',required=True,type=Path)
    p.add_argument('--start',required=True,type=float)
    p.add_argument('--fps',required=True,type=Fraction)
    p.add_argument('--out',required=True,type=Path)
    a=p.parse_args()
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        p.error('FFmpeg and FFprobe are required on PATH.')
    try:
        export(a.base,a.overlays,a.start,a.fps,a.out)
    except (ValueError,OSError,subprocess.CalledProcessError) as exc:
        p.exit(1,f'{exc}\n')


if __name__=='__main__':
    main()
