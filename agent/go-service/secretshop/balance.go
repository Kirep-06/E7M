package secretshop

import (
	"image"
	"strconv"

	"e7m/agent/go-service/pkg/recogtarget"
	"e7m/agent/go-service/taskersink/userlog"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

type amount struct {
	value uint64
	known bool
}

type currency struct {
	balance, before amount
	spent           uint64
	pending         bool
}

// 恢复后丢弃旧读数及扣款前基准，不能据新货架推断上次扣款状态。
func (c *currency) invalidate() {
	c.balance, c.before = amount{}, amount{}
}

func (c *currency) begin() {
	if c.pending {
		c.before = amount{}
	} else if c.spent == 0 {
		c.before = c.balance
	}
	c.pending = true
	c.balance = amount{}
}

func (c *currency) confirm(price uint64) {
	c.spent += price
	c.pending = price == 0
}

func (c *currency) canRead() bool {
	return !c.pending && (c.spent == 0 || c.before.known)
}

func (c *currency) observe(v amount) {
	// 同一批货架的两帧也可能都在显示旧值。只用已确认支出检验时效，
	// 报告仍取原始绝对值，不用余额差记账，也不再次扣除支出。
	if !c.canRead() || c.spent > 0 && (c.before.value < v.value || c.before.value-v.value != c.spent) {
		v = amount{}
	}
	c.balance = v
}

func observeBalances(ctx *maa.Context, id int64, task *maa.Tasker, first, second image.Image) {
	var wantGold, wantSky bool
	userlog.Update(ctx, id, func(owner userlog.Reporter) userlog.Message {
		if r, ok := owner.(*report); ok {
			wantGold = r.gold.canRead()
			wantSky = r.sky.canRead() || (r.pending == "__SecretShopConfirmRefresh" && r.price != 0 && r.sky.before.known)
		}
		return nil
	})
	if !wantGold && !wantSky {
		return
	}
	// 只传原图顶部 60 像素，保留 Common/Currency.json 的绝对坐标。
	a, b := barFrame{img: topBar(first)}, barFrame{img: topBar(second)}
	read := func(node string) amount {
		if a.img == nil || b.img == nil || task.Stopping() {
			return amount{}
		}
		v := a.readAmount(ctx, task, node)
		if !v.known || task.Stopping() || b.readAmount(ctx, task, node) != v {
			return amount{}
		}
		return v
	}
	var gold, sky amount
	// 同帧已经识别过天空石时，金币只复用其图标框，不依赖天空石数值。
	if wantSky {
		sky = read("CommonSkystoneAmount")
	}
	if wantGold {
		gold = read("CommonGoldAmount")
	}
	userlog.Update(ctx, id, func(owner userlog.Reporter) userlog.Message {
		if r, ok := owner.(*report); ok {
			r.gold.observe(gold)
			// Fresh 的识别先于 ClearHitCount 动作成功，回执前暂存而不展示。
			if r.pending == "__SecretShopConfirmRefresh" {
				r.freshSky = sky
			} else {
				r.sky.observe(sky)
			}
		}
		return nil
	})
}

func topBar(img image.Image) image.Image {
	region := image.Rect(0, 0, 1280, 60)
	if sub, ok := img.(interface {
		SubImage(image.Rectangle) image.Image
	}); ok && region.In(img.Bounds()) {
		return sub.SubImage(region)
	}
	return nil
}

type barFrame struct {
	img        image.Image
	skyChecked bool
	skyIcon    maa.Rect
}

// 沿用 MaaEnd bd22e81 ims/sync_item_data.go 的定点识别与 box_index 选择。
// 只读取当前节点的 CurrencyAmount，不进入 SyncItemData 或持久化路径。
func (f *barFrame) readAmount(ctx *maa.Context, task *maa.Tasker, node string) amount {
	if node == "CommonSkystoneAmount" {
		f.skyChecked = true
	}
	d, err := ctx.RunRecognition(node, f.img)
	if err != nil {
		log.Warn().Err(err).Str("node", node).Msg("cannot read shop balance")
		return amount{}
	}
	if d == nil || d.Algorithm != "And" || d.Name != node {
		return amount{}
	}
	if node == "CommonGoldAmount" && missedGoldIcon(d) {
		return f.colorGold(ctx, task)
	}
	if node == "CommonSkystoneAmount" && len(d.CombinedResult) > 0 {
		if icon := d.CombinedResult[0]; icon != nil && icon.Algorithm == "TemplateMatch" && icon.Name == "icon" {
			f.skyIcon = icon.Box
		}
	}
	if !d.Hit || len(d.CombinedResult) != 2 {
		return amount{}
	}
	// v4.1 的组合子结果没有填充 Hit。图标必须有实际命中框。
	icon := d.CombinedResult[0]
	if icon == nil || icon.Algorithm != "TemplateMatch" || icon.Box[2] <= 0 || icon.Box[3] <= 0 {
		return amount{}
	}
	selected, err := recogtarget.SelectDetail(ctx, node, d)
	if err != nil {
		log.Warn().Err(err).Str("node", node).Msg("cannot select currency amount")
		return amount{}
	}
	if selected == nil || selected != d.CombinedResult[1] || selected.Results == nil || selected.Results.Best == nil {
		return amount{}
	}
	value, ok := selected.Results.Best.AsCustom()
	if !ok || value == nil {
		return amount{}
	}
	return parseAmount(value.Detail)
}

func parseAmount(detail string) amount {
	n, err := strconv.ParseUint(detail, 10, 63)
	if err != nil || strconv.FormatUint(n, 10) != detail {
		return amount{}
	}
	return amount{value: n, known: true}
}
