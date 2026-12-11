/* Host renderer; SPDX-License-Identifier: GPL-3.0-only */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../assets/menu-render.h"

static int number(const char *text,int low,int high)
{
    char *end;
    long n=strtol(text,&end,10);
    return *text && !*end && n>=low && n<=high?(int)n:-1;
}

int main(int argc,char **argv)
{
    struct menu_surface s={0,1800,2880,1800,0};
    int selected=0,failed=0;
    if(argc!=1 && argc!=4 && argc!=5 && argc!=6) {
        fprintf(stderr,"Usage: preview [width height selected [bgr [failed]]]\n");
        return 2;
    }
    if(argc>=4) {
        s.width=number(argv[1],480,4096);
        s.height=number(argv[2],500,4096);
        selected=number(argv[3],0,4);
    }
    if(argc>=5)s.bgr=number(argv[4],0,1);
    if(argc>=6)failed=number(argv[5],0,1);
    if(s.width<0 || s.height<0 || selected<0 || s.bgr<0 || failed<0)return 2;
    s.stride=s.width;
    s.fb=calloc((size_t)s.stride*s.height,sizeof(*s.fb));
    if(!s.fb)return 1;
    pipa_render_menu(&s,selected);
    if(failed)pipa_render_failure(&s);
    printf("P6\n%d %d\n255\n",s.width,s.height);
    for(int y=0;y<s.height;y++)for(int x=0;x<s.width;x++) {
        unsigned int color=menu_color(&s,s.fb[y*s.stride+x]);
        unsigned char rgb[3]={color>>16,color>>8,color};
        fwrite(rgb,1,3,stdout);
    }
    free(s.fb);return ferror(stdout)?1:0;
}
