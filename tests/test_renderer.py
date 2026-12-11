# SPDX-License-Identifier: GPL-3.0-only
"""Exercise the actual boot renderer at pipa's portrait panel geometry."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

# Compile the real header into a tiny stand-alone guard-buffer harness. This
# checks framebuffer bounds including row padding, visible selection changes,
# RGB/BGR packing, and invalid geometries without requiring a tablet or Pillow.
HARNESS = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "menu-render.h"
#define GUARD 32
#define SENTINEL 0xa55ac33cu

static void check(int width,int height,int padding)
{
    int stride=width+padding;
    size_t count=(size_t)stride*height;
    unsigned int *raw=malloc((count+2*GUARD)*sizeof(*raw));
    unsigned int *rgb=malloc(count*sizeof(*rgb));
    assert(raw && rgb);
    struct menu_surface s={raw+GUARD,width,height,stride,0};
    for(int selected=0;selected<5;selected++) {
        for(size_t i=0;i<count+2*GUARD;i++)raw[i]=SENTINEL;
        pipa_render_menu(&s,selected);
        pipa_render_failure(&s);
        for(int i=0;i<GUARD;i++)assert(raw[i]==SENTINEL && raw[count+GUARD+i]==SENTINEL);
        size_t lit=0;
        for(int y=0;y<height;y++) {
            for(int x=0;x<width;x++) {
                unsigned int pixel=s.fb[y*stride+x];
                assert(pixel!=SENTINEL);
                if(pixel)lit++;
            }
            for(int x=width;x<stride;x++)assert(s.fb[y*stride+x]==SENTINEL);
        }
        /* Both cards must actually be drawn, not silently rejected as they
         * were with the landscape-only geometry. Selected top border is white. */
        for(int card=0;card<2;card++) {
            int x=menu_x(&s,406+card*372)+menu_scale(&s,10);
            int y=menu_y(&s,327);
            assert(s.fb[y*stride+x]==(selected==card?0xe5e5e5u:0x303030u));
        }
        for(int action=0;action<3;action++) {
            int x=menu_x(&s,497+action*181)+menu_scale(&s,10);
            int y=menu_y(&s,744);
            assert(s.fb[y*stride+x]==(selected==action+2?0xe5e5e5u:0x303030u));
        }
        assert(lit>(size_t)width*height/15);
        assert(lit<(size_t)width*height*3/4);
        assert(s.fb[0]==0 && s.fb[width-1]==0 && s.fb[(height-1)*stride]==0);
        memcpy(rgb,s.fb,count*sizeof(*rgb));
        s.bgr=1;
        pipa_render_menu(&s,selected);
        pipa_render_failure(&s);
        for(int y=0;y<height;y++)for(int x=0;x<width;x++)
            assert(menu_color(&s,s.fb[y*stride+x])==rgb[y*stride+x]);
        s.bgr=0;
    }
    free(rgb);free(raw);
}

int main(void)
{
    check(1800,2880,0);  /* upstream pipa simple-framebuffer */
    check(1800,2880,16); /* possible scanline padding */
    check(2880,1800,7);
    check(3048,2032,0);  /* original landscape menu */
    check(720,1152,5);   /* README preview */
    check(480,500,4);    /* minimum accepted dimensions */
    unsigned int untouched=0x12345678;
    struct menu_surface invalid={&untouched,1,1,1,0};
    pipa_render_menu(&invalid,0);
    pipa_render_failure(&invalid);
    assert(untouched==0x12345678 && !menu_surface_valid(&invalid));
    invalid=(struct menu_surface){NULL,1800,2880,1800,0};
    assert(!menu_surface_valid(&invalid));
    invalid=(struct menu_surface){&untouched,1800,2880,1799,0};
    assert(!menu_surface_valid(&invalid));
    puts("PASS portrait/landscape framebuffer bounds, five selections, RGB/BGR and invalid surfaces");
    return 0;
}
'''


class RendererTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('cc'), 'A C compiler is required for renderer checks')
    def test_framebuffer_bounds_and_selection(self):
        with tempfile.TemporaryDirectory(prefix='pipa-render-') as tmp:
            source = Path(tmp) / 'check.c'
            binary = Path(tmp) / 'check'
            source.write_text(HARNESS)
            command = ['cc', '-std=c11', '-O2', '-Wall', '-Wextra',
                       '-I', str(ROOT / 'assets'), str(source), '-o', str(binary)]
            # Optional stronger instrumentation for local/CI validation.
            if os.environ.get('PIPA_RENDER_ASAN') == '1':
                command[1:1] = ['-fsanitize=address,undefined', '-fno-omit-frame-pointer']
            subprocess.run(command, check=True, capture_output=True, text=True)
            result = subprocess.run([str(binary)], capture_output=True,
                                    text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('PASS portrait/landscape', result.stdout)

    @unittest.skipUnless(shutil.which('cc'), 'A C compiler is required for preview checks')
    def test_preview_rejects_invalid_dimensions_and_choice(self):
        with tempfile.TemporaryDirectory(prefix='pipa-preview-') as tmp:
            binary = Path(tmp) / 'preview'
            subprocess.run(['cc', '-std=c11', '-O2', str(ROOT / 'tools/preview.c'),
                            '-o', str(binary)], check=True, capture_output=True)
            for args in [('1', '2880', '0'), ('1800', '9999999999', '0'),
                         ('1800', '2880', '5'), ('1800x', '2880', '0')]:
                result = subprocess.run([str(binary), *args], capture_output=True)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b'')


if __name__ == '__main__':
    unittest.main()
