package shopenergy

import (
	"image"
	"strings"

	"e7m/agent/go-service/daily"
	"e7m/agent/go-service/pkg/recogtarget"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

type scroll struct{}
type panel struct {
	target string
	labels []maa.OCRResult
}

func samePanel(a, b panel) bool {
	if a.target != b.target || len(a.labels) == 0 || len(a.labels) != len(b.labels) {
		return false
	}
	for i, x := range a.labels {
		y := b.labels[i]
		if x.Text != y.Text || !recogtarget.WithinDrift(recogtarget.RiskNormal, x.Box, y.Box) {
			return false
		}
	}
	return true
}

// 列表必须在手势两侧均有实物锚。保留原搜索方向，已出现目标或售罄时交回原分流。
func (*scroll) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || arg == nil {
		return nil, false
	}
	name := arg.CurrentTaskName
	side := name == "__ShopEnergySideBack" || name == "__ShopEnergySideForward"
	a, b := image.Pt(660, 392), image.Pt(1010, 392)
	labels := "__ShopEnergyShelfLabels"
	if side {
		a, b = image.Pt(115, 228), image.Pt(115, 559)
		labels = "__ShopEnergySideLabels"
	} else if name != "__ShopEnergyShelfBack" && name != "__ShopEnergyShelfForward" {
		return nil, false
	}
	if strings.HasSuffix(name, "Forward") {
		a, b = b, a
	}
	read := func(img image.Image) (panel, maa.Rect, bool) {
		var none panel
		var empty maa.Rect
		if !daily.SwipeMatches(ctx, name, a, b) {
			return none, empty, false
		}
		page, err := ctx.RunRecognition(name+"Source", img)
		if err != nil || page == nil || !page.Hit {
			return none, empty, false
		}
		target, err := ctx.GetAnchor("ShopEnergyTarget")
		if err != nil {
			return none, empty, false
		}
		var missing []string
		switch target {
		case "__ShopEnergyToGeneral", "__ShopEnergyToExchange":
			if !side {
				return none, empty, false
			}
			missing = []string{target + "Source"}
		case "__ShopEnergyFree", "__ShopEnergyFriendshipCard", "__ShopEnergyConquestCard":
			if side {
				return none, empty, false
			}
			tab := "__ShopEnergyGeneral"
			if target == "__ShopEnergyConquestCard" {
				tab = "__ShopEnergyExchange"
			}
			current, err := ctx.RunRecognition(tab, img)
			if err != nil || current == nil || !current.Hit {
				return none, empty, false
			}
			sold := strings.TrimSuffix(target, "Card") + "Sold"
			currentSold, e := ctx.GetAnchor("ShopEnergySold")
			if e != nil || currentSold != sold {
				return none, empty, false
			}
			if target == "__ShopEnergyFree" {
				target += "Source"
			}
			missing = []string{target, sold + "Source"}
		default:
			return none, empty, false
		}
		for _, node := range missing {
			d, err := ctx.RunRecognition(node, img)
			if err != nil || d == nil || d.Hit {
				return none, empty, false
			}
		}
		d, err := ctx.RunRecognition(labels, img)
		if err != nil || d == nil || !d.Hit || d.Results == nil {
			return none, empty, false
		}
		result := panel{target: target}
		var start, end bool
		for _, v := range d.Results.Filtered {
			if v == nil {
				return none, empty, false
			}
			o, ok := v.AsOCR()
			if !ok || o == nil || strings.TrimSpace(o.Text) == "" {
				return none, empty, false
			}
			x, y, w, h := o.Box[0], o.Box[1], o.Box[2], o.Box[3]
			if side {
				start = start || y <= 228
				end = end || y+h >= 559
			} else {
				start = start || x <= 660 && y < 392
				end = end || x+w >= 1010 && y > 392
			}
			result.labels = append(result.labels, *o)
		}
		return result, d.Box, start && end
	}
	_, box, ok := recogtarget.Verify(ctx, arg, recogtarget.RiskNormal, read, samePanel)
	if !ok {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: box}, true
}
