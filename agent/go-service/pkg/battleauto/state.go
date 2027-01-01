// Package battleauto records positive evidence for the current battle in the root task.
package battleauto

import (
	"image"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

const (
	key       = "BattleAutoState"
	ready     = "BattleAutoEnabled"
	confirmed = "BattleAutoConfirmed"
)

type context interface {
	GetAnchor(string) (string, error)
	SetAnchor(string, string) error
	RunRecognition(string, image.Image, ...any) (*maa.RecognitionDetail, error)
}

// Check latches a positive match until a task entry or a confirmed battle boundary resets the anchor.
// A miss only permits the caller to check its own manual-mode evidence.
// An empty field inherits the caller's combat check. Arena also uses it during the
// post-click observation window, where a visible bar must immediately stop retries.
func Check(ctx context, img image.Image, field string) (on, valid bool) {
	state, err := ctx.GetAnchor(key)
	if err != nil || state != ready && state != confirmed {
		return false, false
	}
	if state == confirmed {
		return true, true
	}
	if field != "" {
		battle, err := ctx.RunRecognition(field, img)
		if err != nil || battle == nil || !battle.Hit {
			return false, false
		}
	}
	d, err := ctx.RunRecognition(ready, img)
	if err != nil || d == nil {
		return false, false
	}
	if !d.Hit {
		return false, true
	}
	return true, ctx.SetAnchor(key, confirmed) == nil
}

// Confirmed runs after the arena field check and routes straight to settlement.
type Confirmed struct{}

func (*Confirmed) Run(ctx *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || a == nil || a.Img == nil {
		return nil, false
	}
	on, ok := Check(ctx, a.Img, "")
	if !on || !ok {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: maa.Rect{0, 0, 1, 1}}, true
}
