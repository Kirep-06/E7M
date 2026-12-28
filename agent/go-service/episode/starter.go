package episode

import (
	"encoding/json"
	"image"

	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// Visual features adapted from E7M GuestStarter (255aea511, guest_battle.go).
// The EP pipeline owns the battle loop and performs every click.
type starterSkill struct{}

var _ maa.CustomRecognitionRunner = &starterSkill{}

func skillGlow(img image.Image) int {
	n := 0
	for y := 590; y < 618; y++ {
		for x := 964; x < 1279; x++ {
			r, g, b, _ := img.At(x, y).RGBA()
			if r>>8 > 210 && g>>8 > 170 && b>>8 < 180 {
				n++
			}
		}
	}
	return n
}

// Inspect the interior of a skill slot. Avoid treating a blank or
// fading icon as a ready skill.
func skillDetail(img image.Image, left int) int {
	intensity := func(x, y int) int {
		r, g, b, _ := img.At(x, y).RGBA()
		return int(r>>8) + 2*int(g>>8) + int(b>>8)
	}
	n := 0
	for y := 617; y < 710; y++ {
		for x := left; x < left+88; x++ {
			d := intensity(x, y) - intensity(x+1, y+1)
			if d > 160 || d < -160 {
				n++
			}
		}
	}
	return n
}

func starterChoice(ctx *maa.Context, img image.Image) int {
	lit, err := ctx.RunRecognition("EpisodeAutoLit", img)
	if err != nil || lit == nil || lit.Hit {
		return 0
	}
	if skillDetail(img, 977) < 400 {
		// A normal first tap opens the skill details over the first slot.
		panel, err := ctx.RunRecognition("EpisodeStarterSelected", img)
		if err == nil && panel != nil && panel.Hit && skillDetail(img, 1177) >= 400 {
			return 1220
		}
		return 0
	}
	detail := skillDetail(img, 1177)
	// Two-skill story heroes show a blank third slot even on their turn.
	if detail < 180 && skillDetail(img, 1077) >= 400 {
		return 1020
	}
	cooldown, err := ctx.RunRecognition("EpisodeStarterCooldown", img)
	if err != nil || cooldown == nil {
		return 0
	}
	if cooldown.Hit {
		return 1020
	}
	disabled, err := ctx.RunRecognition("EpisodeStarterDisabled", img)
	if err != nil || disabled == nil {
		return 0
	}
	if disabled.Hit {
		return 1020
	}
	if detail < 400 {
		return 0
	}
	uncertain, err := ctx.RunRecognition("EpisodeStarterUncertain", img)
	if err != nil || uncertain == nil || uncertain.Hit {
		return 0
	}
	return 1220
}

// Compare the interior of the skill icon, excluding animated borders.
// Relative brightness keeps the pattern independent of uniform dimming.
func starterIcon(img image.Image, x, y int) uint16 {
	var cells [16]uint64
	var sum uint64
	for j := 0; j < 64; j++ {
		for i := 0; i < 64; i++ {
			r, g, b, _ := img.At(x+i-32, y+j-32).RGBA()
			v := uint64(r + 2*g + b)
			cells[j/16*4+i/16] += v
			sum += v
		}
	}
	var pattern uint16
	for i, v := range cells {
		if v*16 > sum {
			pattern |= 1 << i
		}
	}
	return pattern
}

// Remember a dispatched double tap only until the turn or skill changes.
type starterTurn struct {
	X    int
	Icon uint16
}

func (*starterSkill) Run(ctx *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || a == nil || a.Img == nil || a.Img.Bounds() != image.Rect(0, 0, 1280, 720) {
		return nil, false
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return nil, false
	}
	preview := a.CurrentTaskName == "EpisodeStarterChoice"
	if !preview && !recogtarget.RoundAvailable(a.TaskID) {
		return nil, false
	}
	manual, err := ctx.RunRecognition("EpisodeStarterManual", a.Img)
	if err != nil || manual == nil || !manual.Hit {
		return nil, false
	}
	var turn starterTurn
	if skillGlow(a.Img) > 450 {
		turn.X = starterChoice(ctx, a.Img)
		if turn.X == 0 {
			return nil, false
		}
		turn.Icon = starterIcon(a.Img, turn.X, 665)
	}
	if !preview {
		var n struct{ Attach progress }
		data, err := ctx.GetNodeJSON("__EpisodeState")
		if err != nil || json.Unmarshal([]byte(data), &n) != nil || n.Attach.AutoClicked || n.Attach.Skill == turn || task.Stopping() {
			return nil, false
		}
		n.Attach.Skill = turn
		if err := ctx.OverridePipeline(map[string]any{"__EpisodeState": map[string]any{"attach": n.Attach}}); err != nil {
			log.Error().Err(err).Msg("保存开荒技能状态失败")
			return nil, false
		}
	}
	if turn.X == 0 {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: maa.Rect{turn.X, 665, 1, 1}}, true
}
