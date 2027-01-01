package secretshop

import (
	"image"
	"image/png"
	"os"
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestShelfRow(t *testing.T) {
	for _, tt := range []struct {
		name                             string
		first, top, height, offset, want int
	}{
		{"top", 95, 150, 8, 0, 0},
		{"top third", 95, 420, 8, 0, 2},
		{"bottom first", 169, 204, 8, 2, 2},
		{"bottom fourth", 169, 660, 8, 2, 5},
		{"crosses rows", 95, 238, 8, 0, -1},
		{"above first", 95, 94, 8, 0, -1},
		{"partial fifth", 95, 675, 8, 0, -1},
		{"missing button", 95, 180, 0, 0, -1},
	} {
		t.Run(tt.name, func(t *testing.T) {
			got, ok := shelfRow(maa.Rect{0, tt.first, 20, 20}, maa.Rect{1170, tt.top, 8, tt.height}, tt.offset)
			if ok != (tt.want >= 0) || ok && got != tt.want {
				t.Fatalf("got (%d, %t), want row %d", got, ok, tt.want)
			}
		})
	}
}

type slideHits map[string]uint64

func (h slideHits) GetHitCount(name string) (uint64, error) { return h[name], nil }

func TestDateNoticeAloneDoesNotResetSlideLimit(t *testing.T) {
	h := slideHits{}
	for _, name := range []string{"__SecretShopSlide", "__SecretShopRetrySlide", "__SecretShopSlide"} {
		if !canSlide(h) {
			t.Fatal("blocked before third slide")
		}
		h[name]++
		h["__SecretShopUnconfirmedDate"]++
	}
	if canSlide(h) {
		t.Fatal("fourth slide allowed after date change")
	}
	if canSlide(slideHits{"__SecretShopSlide": 1, "__SecretShopRetrySlide": 1, "__SecretShopLastSlide": 1}) {
		t.Fatal("last slide did not consume the remaining attempt")
	}
}

func TestShelfIconFlash(t *testing.T) {
	load := func(name string) image.Image {
		f, err := os.Open("../../../tests/E7MTestset/ADB/Default/Scene/" + name + ".png")
		if err != nil {
			t.Fatal(err)
		}
		defer f.Close()
		img, err := png.Decode(f)
		if err != nil {
			t.Fatal(err)
		}
		return img
	}
	sold, book := load("ShopBookSold"), load("ShopBook")
	if iconStable(sold, sold, 95) || iconStable(sold, book, 95) || iconStable(book, sold, 530) {
		t.Fatal("flash or changing icon treated as stable")
	}
	if !iconStable(book, book, 95) || !iconStable(sold, sold, 530) {
		t.Fatal("stable icon rejected")
	}
}
