"""Prepare the three reference faces in the film workspace, online or from a local cache."""
import argparse
from pathlib import Path
import subprocess
import tempfile

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

from film import WORKSPACE, sha

NOTO = 'notofonts/noto-cjk', 'f8d157532fbfaeda587e826d4cd5b21a49186f7c'
GOLOS = 'google/fonts', 'd50d12f162efc7bde4ce60f64b03949c56c9f317'
SOURCES = [
    (*NOTO, 'Sans/OTF/SimplifiedChinese/NotoSansCJKsc-Medium.otf',
     'NotoSansCJKsc-Medium.otf', 'ca094f6b0001fb048ca39ddd797a0cdb0179e1e55c6561e111c49c3e6a61d7b7'),
    (*NOTO, 'Serif/OTF/SimplifiedChinese/NotoSerifCJKsc-SemiBold.otf',
     'NotoSerifCJKsc-SemiBold.otf', 'd627b53dbcde61e07de1498d2623a8b287f78585ffbc90cc0618d0caaa2ed6b0'),
    (*GOLOS, 'ofl/golostext/GolosText%5Bwght%5D.ttf',
     'GolosText.ttf', '7beaf350d662e9304e61f0781d90ff340ed013c04b2e56607a160db444be2a4c'),
]


def install(tmp, dest):
    if dest.is_symlink():
        raise ValueError(f'拒绝写入链接 {dest}')
    if dest.exists():
        if sha(dest) != sha(tmp):
            raise ValueError(f'已有不同字体，保留原文件 {dest}')
        return
    dest.hardlink_to(tmp)


def prepare(folder, local=None):
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as scratch:
        for repo, ref, path, name, checksum in SOURCES:
            target = folder/name
            if target.is_symlink():
                raise ValueError(f'字体路径是链接 {target}')
            if target.exists():
                if sha(target) != checksum:
                    raise ValueError(f'已有不同字体，保留原文件 {target}')
                continue
            temp = Path(scratch)/name
            if local:
                temp.write_bytes((local/name).read_bytes())
            else:
                url = f'https://api.github.com/repos/{repo}/contents/{path}?ref={ref}'
                subprocess.run(['curl','-q','-fsSL','--proto','=https','--retry','2','--connect-timeout','20',
                                '--max-time','300','-H','Accept: application/vnd.github.raw+json',
                                '-o',str(temp),url], check=True)
            if sha(temp) != checksum:
                raise ValueError(f'字体校验失败 {name}')
            install(temp, target)
            print('已核对', name)
        tmp = Path(scratch)/'GolosText540.ttf'
        with TTFont(folder/'GolosText.ttf', recalcTimestamp=False) as font:
            fixed = instantiateVariableFont(font, {'wght': 540})
            fixed.recalcTimestamp = False
            fixed.save(tmp)
        install(tmp, folder/tmp.name)
    print('就绪', folder)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--from-dir', type=Path, help='使用该目录中的三个源文件，全程离线')
    args = parser.parse_args()
    prepare(WORKSPACE/'assets/fonts', args.from_dir)
