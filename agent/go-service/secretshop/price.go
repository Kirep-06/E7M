package secretshop

import (
	"crypto/sha256"
	"fmt"
	"os"
	"path/filepath"

	"e7m/agent/go-service/pkg/fsutil"
	"e7m/agent/go-service/pkg/pienv"
	"e7m/agent/go-service/pkg/recogtarget"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

type quote struct {
	node, file string
	price      uint64
	hash       string
}

// 单价在开窗这一帧的货架按钮上，确认框只问是否刷新。
var refresh = quote{"__SecretShopShelf", "Refresh.png", 3, "254207d5fb0d857adb5e9e1156a56e184df9fd0a901e7c01c819f39795b9b546"}

func priceFor(name string) *quote {
	if name == "__SecretShopOpenRefresh" {
		return &refresh
	}
	for i := range products {
		if name == products[i].buy {
			return &products[i].quote
		}
	}
	return nil
}

// 只消费当前动作关联的识别详情。资源缺失、被覆盖或识别层次变化均省略金额。
func (q *quote) match(ctx *maa.Context, action maa.NodeActionDetail) uint64 {
	if ctx == nil || action.RecognitionID == 0 {
		return 0
	}
	t := ctx.GetTasker()
	if t == nil || t.Stopping() {
		return 0
	}
	d, err := t.GetRecognitionDetail(action.RecognitionID)
	if err != nil {
		return 0
	}
	d, err = recogtarget.Unwrap(ctx, d)
	if err != nil {
		return 0
	}
	best := q.priceHit(d, action.Name)
	if best == nil {
		return 0
	}
	hit, ok := best.AsTemplateMatch()
	if !ok || hit == nil || !q.verifiedHit(*hit) {
		return 0
	}
	node, err := ctx.GetNode(q.node)
	if err != nil || !q.verifiedNode(node) || !q.verifiedFile() {
		return 0
	}
	return q.price
}

// 从货架商品或刷新底栏取出价格子识别，层级不符时不猜测其他位置。
func (q *quote) priceHit(d *maa.RecognitionDetail, name string) *maa.RecognitionResult {
	if d == nil || !d.Hit || d.Name != name || d.Algorithm != "And" {
		return nil
	}
	if q == &refresh {
		if len(d.CombinedResult) != 1 && !(len(d.CombinedResult) == 2 && d.CombinedResult[1] != nil && d.CombinedResult[1].Name == "__SecretShopUpdate" && d.CombinedResult[1].Box == d.Box) {
			return nil
		}
	} else if len(d.CombinedResult) != 2 || d.CombinedResult[1] == nil || d.CombinedResult[1].Name != "InBusinessInputClear" {
		return nil
	}
	sub := d.CombinedResult[0]
	if q == &refresh {
		if sub == nil || sub.Name != "__SecretShopBottomLayout" || len(sub.CombinedResult) != 5 {
			return nil
		}
		sub = sub.CombinedResult[4]
	}
	if sub == nil || sub.Name != q.node || sub.Algorithm != "And" || len(sub.CombinedResult) != q.parts() {
		return nil
	}
	price := sub.CombinedResult[0]
	if price == nil || price.Results == nil {
		return nil
	}
	return price.Results.Best
}

// 刷新底栏有两项，商品行依次为标价、同排图标、可购标记、相对点击框和货架。
func (q *quote) parts() int {
	if q == &refresh {
		return 2
	}
	return 5
}

// 当前生效的节点可能被覆盖，核对价格模板和匹配方式后才能采用原单价。
func (q *quote) verifiedNode(node *maa.Node) bool {
	if node == nil || node.Recognition == nil {
		return false
	}
	and, ok := node.Recognition.Param.(*maa.AndRecognitionParam)
	if !ok || and == nil || len(and.AllOf) != q.parts() || and.AllOf[0].Inline == nil {
		return false
	}
	match, ok := and.AllOf[0].Inline.Param.(*maa.TemplateMatchParam)
	if !ok || match == nil || match.GreenMask || len(match.Template) != 1 || match.Template[0] != "SecretShop/"+q.file {
		return false
	}
	method := maa.TemplateMatchMethodCCOEFF_NORMED
	if q == &refresh {
		method = maa.TemplateMatchMethodSQDIFF_NORMED_Inverted
	}
	return match.Method == method
}

func (q *quote) verifiedHit(hit maa.TemplateMatchResult) bool {
	if q == &refresh {
		// MaaFramework 166dad1d TemplateMatcher.cpp: 10001 = 1 - SQDIFF_NORMED。
		// 亚服简中原帧均 >= 0.99995。0.9 的货架判据不足以核实图标旁的数字 3。
		return hit.Box == (maa.Rect{80, 637, 72, 45}) && hit.Score >= 0.9999 && hit.Score <= 1
	}
	return hit.Box[0] >= 1116 && hit.Box[0] <= 1129 && hit.Box[1] >= 88 && hit.Box[1] <= 615 &&
		hit.Box[2] == 112 && hit.Box[3] == 30 && hit.Score >= 0.976 && hit.Score <= 1
}

// 同名模板换图也必须重新核价。按 PI 资源和控制器附加目录检查覆盖。
func (q *quote) verifiedFile() bool {
	base, err := fsutil.InstallDir()
	if err != nil {
		return false
	}
	roots := []string{"resource"}
	if r := pienv.GetResource(); r != nil && len(r.Path) > 0 {
		roots = append([]string{}, r.Path...)
	}
	if c := pienv.GetController(); c != nil && len(c.AttachResourcePath) > 0 {
		roots = append(roots, c.AttachResourcePath...)
	} else {
		roots = append(roots, "resource_adb")
	}
	found := false
	for _, root := range roots {
		if !filepath.IsAbs(root) {
			root = filepath.Join(base, root)
		}
		raw, err := os.ReadFile(filepath.Join(root, "image", "SecretShop", q.file))
		if os.IsNotExist(err) {
			continue
		}
		if err != nil || fmt.Sprintf("%x", sha256.Sum256(raw)) != q.hash {
			return false
		}
		found = true
	}
	return found
}
