"""Two-frame, disposable rendering and codec probe. No production project is opened."""
import json
import os
from pathlib import Path
import subprocess
import sys

SCRIPT = Path(__file__).resolve()
WIDTH, HEIGHT = 160, 96


def _fixture():
    # The blue post moves left in the image as the camera trucks right.
    # The red proxy moves right faster than the camera.
    def camera(x):
        return dict(position=[x, -4, .85], target=[x, 0, .85], lens=36)

    story = '环境自检。红色代理从左移到右，蓝色方柱在后方。'
    shot = dict(id='test', start=0, end=1, dialogue='', source_text=story,
                camera_start=camera(-.25), camera_end=camera(.25))
    actor = dict(id='probe', height_m=1.7, color=[.9, .01, .01],
                 keys=[dict(time=t, position=[x, 0, 0]) for t, x in ((0, -1), (.5, 1), (1, 1))])
    clip = dict(id='check', duration=1, fps=2, width=WIDTH, height=HEIGHT,
                storyboard_text=story, shots=[shot], actors=[actor])
    post = dict(id='post', role='prop', kind='box', color=[.01, .01, .9], bevel=0,
                size=[.7, .7, 1.7], location=[0, 2, .85])
    return dict(schema_version=1, scene_id='env_test', units='meters', up_axis='Z',
                bounds=[-6, -6, 6, 6], clips=[clip], objects=[post],
                views=[dict(camera(x), id=f'v{i}') for i, x in enumerate((-3, -1, 1, 3))])


def _in_blender():
    """Reuse production builder, project audit and video code in two isolated Blender runs."""
    import bpy
    if not bpy.app.background or not __debug__:
        raise RuntimeError('Environment probe requires background Blender without Python optimization')
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(SCRIPT.parent))
    operation, folder = sys.argv[sys.argv.index('--') + 1:]
    work = Path(folder)
    root = work / 'build' / 'check'

    def invoke(module, *args):
        sys.argv = [module.__name__, '--', *map(str, args)]
        module.main()

    if operation in ('blender', 'three', 'cpp'):
        import build_scene
        import validate_blend
        invoke(build_scene, '--fixture-unregistered', '--spec', work / 'test.json',
               '--out', root.parent, '--capture', operation,
               '--render', 'clips' if operation == 'blender' else 'none')
        invoke(validate_blend, '--output', root)
    elif operation == 'codec':
        import blender_video
        params = ('--width', WIDTH, '--height', HEIGHT, '--fps', 2, '--frames', 2)
        movie = work / 'check.mp4'
        invoke(blender_video, 'encode', '--input', root / 'frames', '--output', movie,
               '--quality', 'PERC_LOSSLESS', *params)
        invoke(blender_video, 'decode', '--input', movie, '--output', work / 'decoded', *params)
    else:
        raise ValueError('Unknown Blender probe')


def _check_motion(paths):
    import numpy as np
    from PIL import Image
    from render_audit import check
    check(len(paths) == 2, 'Expected two environment-test frames')
    for path, direction in zip(paths, (-1, 1)):
        with Image.open(path) as im:
            check(im.format == 'PNG' and im.size == (WIDTH, HEIGHT), 'Wrong probe image size or format')
            r, g, b = np.asarray(im.convert('RGB'), dtype=np.int16).transpose(2, 0, 1)
        red = np.where(r > np.maximum(g, b) + 50)[1]
        blue = np.where(b > np.maximum(g, r) + 50)[1]
        check(red.size > 100 and abs(red.mean() - (80 + 30 * direction)) < 8,
              f'Moving proxy absent or misplaced in {path.name}')
        check(blue.size > 100 and abs(blue.mean() - (80 - 7 * direction)) < 5,
              f'Static object absent or camera motion incorrect in {path.name}')


def run_smoke(backend: str, info: dict, work: Path) -> dict:
    """The caller owns a fresh empty working directory and removes it after this call."""
    from render_audit import check, check_saved_audit, finish_render, read, verify_bundle, write
    check(backend in ('blender', 'three', 'cpp') and info.get('backend', backend) == backend,
          'Mismatched probe backend')
    work = work.resolve(strict=True)
    check(work.is_dir() and not any(work.iterdir()), 'Environment test requires an empty directory')
    root = work / 'build' / 'check'
    config = work / 'blender-config'
    config.mkdir()

    def run(stage, cmd):
        result = subprocess.run(cmd, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                timeout=90, env=dict(os.environ, BLENDER_USER_CONFIG=str(config)))
        output = result.stdout.decode('utf-8', 'replace').strip()
        if result.returncode:
            raise RuntimeError(f'{stage} environment test failed ({result.returncode})\n{output[-1600:]}')
        return output

    blender = [info['blender'], '--background', '--factory-startup', '--disable-autoexec',
               '--python-exit-code', '1', '--python', SCRIPT, '--']
    write(work / 'test.json', _fixture())
    run('Blender project', [*blender, backend, work])
    spec = read(root / 'timeline-v2.json')
    bundle, track = verify_bundle(root, spec, backend)
    check_saved_audit(root, spec)
    if backend == 'three':
        out = run('Three.js', [info['node'], SCRIPT.with_name('three_render.mjs'),
                               info['three_runtime'], info['browser'], root])
        report = json.loads(out.splitlines()[-1])
    elif backend == 'cpp':
        from cpp_render import draw
        try:
            report = draw(info, root, bundle, track, work)
        except Exception as exc:
            log = work / 'cpp.log'
            if not log.is_file():
                raise
            raise RuntimeError(str(exc) + '\n' + log.read_text('utf8', errors='replace')[-800:]) from exc
    else:
        report = {'device': 'Blender Workbench', 'rendered': 2}
    finish_render(root, backend, report)
    _check_motion(sorted((root / 'frames').glob('*.png')))
    run('Blender H.264', [*blender, 'codec', work])
    _check_motion(sorted((work / 'decoded').glob('*.png')))
    return {'device': report['device'], 'frames': report['rendered'], 'blender': bundle['blender'],
            'project_reopened': True, 'h264_roundtrip': True}


if __name__ == '__main__':
    _in_blender()
