package recogtarget

import (
	"image"
	"testing"
)

func TestSameRegion(t *testing.T) {
	a := image.NewRGBA(image.Rect(0, 0, 8, 8))
	b := image.NewRGBA(image.Rect(0, 0, 9, 8))
	r := image.Rect(2, 1, 6, 5)
	b.Pix[b.PixOffset(6, 4)] = 1
	if !sameRegion(a, b, r) || sameRegion(a, b, image.Rectangle{}) || sameRegion(a, b, b.Bounds()) {
		t.Fatal("region bounds")
	}
	b.Pix[b.PixOffset(5, 4)] = 1
	if sameRegion(a, b, r) {
		t.Fatal("last pixel changed")
	}
}
