package recogtarget

import (
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestActionText(t *testing.T) {
	hit := &maa.RecognitionDetail{Name: "result", Hit: true}
	for _, c := range []struct {
		name, current string
		detail        *maa.RecognitionDetail
		empty, failed bool
		calls         int
		want          string
	}{
		{"reuse", "result", hit, false, false, 0, "current"},
		{"missing", "result", nil, false, false, 1, "fresh"},
		{"different action", "other", hit, false, false, 1, "fresh"},
		{"different node", "result", &maa.RecognitionDetail{Name: "other", Hit: true}, false, false, 1, "fresh"},
		{"miss", "result", &maa.RecognitionDetail{Name: "result"}, false, false, 1, "fresh"},
		{"empty", "result", hit, true, false, 1, "fresh"},
		{"capture failed", "result", nil, false, true, 1, ""},
	} {
		t.Run(c.name, func(t *testing.T) {
			calls := 0
			got := ActionText(&maa.CustomActionArg{CurrentTaskName: c.current, RecognitionDetail: c.detail}, "result", func(d *maa.RecognitionDetail) string {
				if d != c.detail {
					return "fresh"
				}
				if c.empty {
					return ""
				}
				return "current"
			}, func() *maa.RecognitionDetail {
				calls++
				if c.failed {
					return nil
				}
				return &maa.RecognitionDetail{Name: "result", Hit: true}
			})
			if got != c.want || calls != c.calls {
				t.Fatalf("got %q, captures %d", got, calls)
			}
		})
	}
}
