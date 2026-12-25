package currency

import (
	"image"
	"math/bits"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

type amount struct{}

var _ maa.CustomRecognitionRunner = &amount{}

// 顶栏数字高 17 像素，每列一个掩码，最低位为顶部。两侧留白用于对齐抗锯齿边缘。
type glyph [13]uint32

// 数字 0 到 9，取自两个账号 720p 顶栏的实际字形。
var digits = [...]glyph{
	{0, 0x1fe0, 0x7ffc, 0xfffe, 0xe00e, 0x1c006, 0x1c007, 0xc006, 0xf01e, 0x7ffc, 0x3ff8},       // 0
	{0, 0x18, 0x18, 0x1c, 0xe, 0xfffe, 0xfffe},                                                  // 1
	{0, 0x8000, 0xe01c, 0xf01e, 0xf80e, 0xdc06, 0xcf07, 0xc786, 0xc3fe, 0xc0fc, 0xc030},         // 2
	{0, 0x4000, 0xe00c, 0xe00e, 0xc186, 0x1c186, 0x1c186, 0xc386, 0xf7fe, 0x7e7c, 0x3c10},       // 3
	{0, 0x1c00, 0x1e00, 0x1f80, 0x1be0, 0x18f0, 0x183c, 0x181e, 0xffc6, 0xffc0, 0x1800, 0x1800}, // 4
	{0, 0x6180, 0xe3fe, 0xc1fe, 0x1c186, 0x1c186, 0x1c1c6, 0xc186, 0xff86, 0x7f06, 0x1c00},      // 5
	{0, 0x780, 0x3ff8, 0xfffc, 0xe19e, 0x1c1c6, 0x1c0c6, 0x1c1c7, 0xe1c6, 0xff8e, 0x7f04},       // 6
	{0, 0x6, 0x6, 0x6, 0xe006, 0xf806, 0x3f06, 0xfc6, 0x3fe, 0x7e, 0x1e},                        // 7
	{0, 0x1800, 0x7e7c, 0xfffe, 0xc3ce, 0x1c386, 0x1c387, 0x1c386, 0xe7fe, 0xfefc, 0x3c30},      // 8
	{0, 0xf0, 0xc3fc, 0xc7fe, 0x1c70e, 0x1c606, 0x1c607, 0xc706, 0xff9e, 0x7ffc, 0x1ff8},        // 9
}

func digit(columns []uint32) (byte, bool) {
	if len(columns) < 5 || len(columns) > 11 {
		return 0, false
	}
	best, second := 222, 222
	var result byte
	for n, ref := range digits {
		score := 222
		for offset := 0; offset <= 2; offset++ {
			var candidate glyph
			copy(candidate[offset:], columns)
			diff := 0
			for i, col := range candidate {
				diff += bits.OnesCount32(col ^ ref[i])
			}
			score = min(score, diff)
		}
		if score < best {
			second, best = best, score
			result = '0' + byte(n)
		} else {
			second = min(second, score)
		}
	}
	return result, best <= 32 && second-best >= 4
}

// 从图标右侧开始，仅取第一组连续白字。相邻图标前的空隙比字间距宽。
func read(img image.Image, roi maa.Rect) (*maa.CustomRecognitionResult, bool) {
	x, y, w, h := roi[0], roi[1], roi[2], roi[3]
	if img == nil || h != 17 || w <= 0 || !image.Rect(x, y, x+w, y+h).In(img.Bounds()) {
		return nil, false
	}
	cols := make([]uint32, w)
	for i := range cols {
		for j := 0; j < h; j++ {
			r, g, b, _ := img.At(x+i, y+j).RGBA()
			if min(r, g, b)>>8 > 135 {
				cols[i] |= 1 << j
			}
		}
	}
	var value []byte
	first, end, group := 0, 0, 0
	grouped := false
	for i := 0; i < w; {
		if cols[i] == 0 {
			i++
			continue
		}
		if i-end > 6 {
			break
		}
		start := i
		var mask uint32
		for i < w && cols[i] != 0 {
			mask |= cols[i]
			i++
		}
		if i == w {
			return nil, false
		}
		if len(value) == 0 {
			first = start
		}
		end = i
		if i-start <= 4 && mask&0xfff == 0 {
			if group == 0 || group > 3 || (grouped && group != 3) {
				return nil, false
			}
			grouped = true
			group = 0
			continue
		}
		d, ok := digit(cols[start:i])
		if !ok {
			return nil, false
		}
		value = append(value, d)
		group++
	}
	if len(value) == 0 || (grouped && group != 3) || (len(value) > 1 && value[0] == '0') {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: maa.Rect{x + first, y, end - first, h}, Detail: string(value)}, true
}

func (*amount) Run(_ *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if arg == nil {
		return nil, false
	}
	return read(arg.Img, arg.Roi)
}
