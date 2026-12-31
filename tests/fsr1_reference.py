"""Scalar grayscale EASU reference from AMD's MIT FSR1 equations.

Uses direct texel lookup, separately from the production shader's gather ABI.
This tests edge direction, tap placement, noninteger mapping and color transfer.
AMD's approximate reciprocal bit constants are from vendored ffx_a.h.
"""
import math
import struct


def as_bits(value):
    return struct.unpack('<I', struct.pack('<f', value))[0]


def as_float(value):
    return struct.unpack('<f', struct.pack('<I', value))[0]


def reciprocal(value):
    return as_float(0x7ef07ebb - as_bits(value))


def encode(value):
    return value * 12.92 if value <= .0031308 else 1.055 * value ** (1 / 2.4) - .055


def decode(value):
    return value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4


def grayscale_easu(pixels, iw, ih, ow, oh, encoded_input=False):
    result = []
    offsets = [(0,-1),(1,-1),(-1,0),(0,0),(1,0),(2,0),
               (-1,1),(0,1),(1,1),(2,1),(0,2),(1,2)]
    for y in range(oh):
        for x in range(ow):
            # Match the FP32 coordinate setup. At an exact source texel boundary,
            # an all-double reference can choose the opposite 12-tap footprint.
            f32 = lambda value: as_float(as_bits(value))
            sx = f32(f32(x * f32(iw / ow)) + f32(f32(.5 * iw / ow) - .5))
            sy = f32(f32(y * f32(ih / oh)) + f32(f32(.5 * ih / oh) - .5))
            ox, oy = math.floor(sx), math.floor(sy)
            px, py = sx - ox, sy - oy
            colors = [encode(pixels[(min(ih-1,max(0,oy+dy))*iw + min(iw-1,max(0,ox+dx)))*4]/255)
                      for dx,dy in offsets]
            if encoded_input:
                colors = [round(v*255)/255 for v in colors]
            # b,c,e,f,g,h,i,j,k,l,n,o; grayscale FSR luma is twice the channel.
            b,c,e,f,g,h,i,j,k,l,n,o = [2*v for v in colors]
            corners = [((1-px)*(1-py),(b,e,f,g,j)),(px*(1-py),(c,f,g,h,k)),
                       ((1-px)*py,(f,i,j,k,n)),(px*py,(g,j,k,l,o))]
            dx, dy, length = 0., 0., 0.
            for weight,(up,left,center,right,down) in corners:
                gx, gy = right-left, down-up
                dx += weight*gx
                dy += weight*gy
                lx = min(1.,abs(gx)*reciprocal(max(abs(right-center),abs(center-left))))
                ly = min(1.,abs(gy)*reciprocal(max(abs(down-center),abs(center-up))))
                length += weight*(lx*lx+ly*ly)
            norm = dx*dx+dy*dy
            if norm < 1/32768:
                dx,dy=1.,0.
            else:
                inv = as_float(0x5f347d74-(as_bits(norm)>>1))
                dx,dy=dx*inv,dy*inv
            length=(length*.5)**2
            stretch=(dx*dx+dy*dy)*reciprocal(max(abs(dx),abs(dy)))
            along,across=1+(stretch-1)*length,1-.5*length
            lobe=.5+(.21-.5)*length
            limit=reciprocal(lobe)
            total,value=0.,0.
            for color,(tx,ty) in zip(colors,offsets):
                ax,ay=tx-px,ty-py
                rx,ry=(ax*dx+ay*dy)*along,(-ax*dy+ay*dx)*across
                distance=min(rx*rx+ry*ry,limit)
                window=(.4*distance-1)**2
                weight=(1.5625*window-.5625)*(lobe*distance-1)**2
                total+=weight;value+=color*weight
            neighbors=[colors[v] for v in (3,4,7,8)]
            filtered=min(max(neighbors),max(min(neighbors),value/total))
            # EASU's UNORM temporary quantizes perceptual values before RCAS bypass.
            quantized=round(max(0.,min(1.,filtered))*255)/255
            result.append(round(decode(quantized)*255))
    return result
