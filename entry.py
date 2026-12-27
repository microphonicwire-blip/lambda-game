import atexit, base64, collections, colorsys, copy, dataclasses, datetime, enum, functools  # noqa
import ctypes, hashlib, heapq, importlib.machinery, io, itertools, json, lzma, math, pathlib, queue, random, re, runpy, shutil  # noqa
import socket, ssl, string, struct, subprocess, sys, tempfile, textwrap, threading, time  # noqa
import traceback, typing, urllib.parse, urllib.request, zlib  # noqa
import pygame  # noqa
import numpy  # noqa
import pygame.surfarray  # noqa
try:
    import pygame._sdl2.video  # noqa  (hides the window while a rust game is open)
except ImportError:
    pass
try:
    import certifi  # noqa
except ImportError:
    pass
try:
    import numba  # noqa  (fast gas kernels, the game falls back to numpy without it)
except Exception:
    pass
try:
    import moderngl, glcontext  # noqa  (gpu switch in kiwi utopia, optional)
except Exception:
    pass


def test_build():
    # logicsim-test.exe: own folder with a copy of the saves, and no updates, so it never mixes with the real game
    import shutil
    base = os.environ.get('APPDATA') if os.name == 'nt' else os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share')
    base = base or os.path.expanduser('~')
    old, new = os.path.join(base, 'logicsim'), os.path.join(base, 'logicsim-test')
    if os.path.isdir(old) and not os.path.exists(new):
        try:
            shutil.copytree(old, new, ignore=shutil.ignore_patterns('code', 'jit', 'version.txt', 'whatsnew.*', '*.log'))
        except (OSError, shutil.Error):
            pass
    os.makedirs(new, exist_ok=True)
    os.environ['LOGICSIM_SAVE'] = os.path.join(new, 'save.json')
    os.environ['LOGICSIM_TEST'] = '1'


def selftest(path):
    # logicsim --selftest out.txt: is everything in the exe, and does the gpu do its job
    out = []
    try:
        import current
        out.append('saves in ' + os.path.dirname(current.base_save_path()))
        out.append(f'numba {numba.__version__}, moderngl {moderngl.__version__}')
        # play it like a person: open kiwi utopia, let it run a bit, close the window
        steps = []
        real = current.GasSim.step

        def step(sim):
            real(sim)
            steps.append(1)

        def keys():
            for _ in range(2):      # chemistry, kiwi utopia
                time.sleep(3)
                pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_1, mod=0, unicode='1'))
            current.NB_READY.wait(90)
            time.sleep(5)
            pygame.event.post(pygame.event.Event(pygame.QUIT))
        current.GasSim.step = step
        threading.Thread(target=keys, daemon=True).start()
        sys.argv = sys.argv[:1]
        current.main()
        current.GasSim.step = real
        fast = current.HAVE_NUMBA and len(getattr(current.k_move, 'signatures', ())) > 0
        out.append(f'kiwi utopia {"ok" if len(steps) > 50 else "BROKEN"}, {len(steps)} steps, fast kernels {"ok" if fast else "BROKEN"}')
        side = current.SideGame()
        sizes = [os.path.getsize(side.unpack(current.side_find(n))) for n in current.SIDE]
        out.append(f'rust games ok, {sizes} bytes')
        g = current.GasGPU(226, 154)
        out += [f"{g.ctx.info['GL_VENDOR']} | {g.name} | {g.ctx.info['GL_VERSION']}", f'gpu ok, off by {g.check():.3g} atm']
    except Exception:
        out.append(traceback.format_exc())
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(out) + '\n')


import os  # noqa
if 'test' in os.path.basename(sys.executable).lower() and getattr(sys, 'frozen', False) and 'LOGICSIM_SAVE' not in os.environ:
    test_build()
import launcher  # noqa

if __name__ == '__main__':
    if '--selftest' in sys.argv[:-1]:
        selftest(sys.argv[sys.argv.index('--selftest') + 1])
    else:
        launcher.main()
