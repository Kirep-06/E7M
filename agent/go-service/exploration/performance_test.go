package exploration

import (
	"image"
	"image/draw"
	"image/png"
	"os"
	"testing"

	"github.com/rs/zerolog"
)

func BenchmarkPortraitColor(b *testing.B) {
	file, err := os.Open("../../../assets/resource/image/DimensionalExploration/HeroDestina.png")
	if err != nil {
		b.Fatal(err)
	}
	defer file.Close()
	ref, err := png.Decode(file)
	if err != nil {
		b.Fatal(err)
	}
	screen := image.NewRGBA(image.Rect(0, 0, 1280, 720))
	draw.Draw(screen, ref.Bounds(), ref, image.Point{}, draw.Src)
	f := frame{img: screen}
	area := box{0, 0, ref.Bounds().Dx(), ref.Bounds().Dy()}
	b.ReportAllocs()
	for b.Loop() {
		if !f.portraitColor(area, ref) {
			b.Fatal("template and original pixels differ")
		}
	}
}

// Build with go test -c ./exploration and run the test binary from assets/
// to use the same resource root as the agent.
func BenchmarkExploreTemplates(b *testing.B) {
	if _, err := os.Stat("resource/image/DimensionalExploration/RankPanel.png"); err != nil {
		b.Skip("run the test binary from assets/")
	}
	level := zerolog.GlobalLevel()
	zerolog.SetGlobalLevel(zerolog.WarnLevel)
	b.Cleanup(func() { zerolog.SetGlobalLevel(level) })
	b.ReportAllocs()
	for b.Loop() {
		f := frame{}
		for _, name := range []string{"MapFooter", "RankPanel", "HeroDestina"} {
			if f.recruitTemplate("DimensionalExploration/"+name+".png") == nil {
				b.Fatal(name)
			}
		}
	}
}
