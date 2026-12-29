package shopenergy

import (
	"encoding/json"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

type resetSearch struct{}

// 两个方向各用原生累计命中数。切换目标只分配该目标尚未使用的次数，日切不清零。
type searchBudget struct {
	Target string
	Start  [2]uint64
	Used   map[string][2]uint64
}

func (b *searchBudget) selectTarget(target string, hits [2]uint64, limit uint64) ([2]uint64, bool) {
	var caps [2]uint64
	if target == "" || b.Used == nil {
		return caps, false
	}
	if b.Target != "" {
		prev := b.Used[b.Target]
		for i, h := range hits {
			if h < b.Start[i] || prev[i] > limit || h-b.Start[i] > limit-prev[i] {
				return caps, false
			}
			prev[i] += h - b.Start[i]
		}
		b.Used[b.Target] = prev
	}
	used := b.Used[target]
	for i, h := range hits {
		if used[i] > limit {
			return caps, false
		}
		caps[i] = h + (limit - used[i])
	}
	b.Target, b.Start = target, hits
	return caps, true
}

func (*resetSearch) Run(ctx *maa.Context, arg *maa.CustomActionArg) bool {
	if ctx == nil || arg == nil {
		return false
	}
	target, err := ctx.GetAnchor("ShopEnergyTarget")
	if err != nil {
		return false
	}
	var prefix string
	var limit uint64
	switch target {
	case "__ShopEnergyToGeneral", "__ShopEnergyToExchange":
		prefix, limit = "__ShopEnergySide", 2
	case "__ShopEnergyFree", "__ShopEnergyFriendshipCard", "__ShopEnergyConquestCard":
		prefix, limit = "__ShopEnergyShelf", 3
	default:
		return false
	}
	name := arg.CurrentTaskName
	if name != "__ShopEnergyReset"+prefix[len("__ShopEnergy"):] {
		return false
	}
	count, err := ctx.GetHitCount(name)
	if err != nil || count == 0 {
		return false
	}
	nodes := [2]string{prefix + "Back", prefix + "Forward"}
	var hits [2]uint64
	for i, node := range nodes {
		hits[i], err = ctx.GetHitCount(node)
		if err != nil {
			return false
		}
	}
	key := name + "Budget"
	b := searchBudget{Used: make(map[string][2]uint64)}
	if count > 1 {
		raw, e := ctx.GetAnchor(key)
		if e != nil || json.Unmarshal([]byte(raw), &b) != nil || b.Target == "" {
			return false
		}
	} else if hits != [2]uint64{} {
		return false
	}
	caps, ok := b.selectTarget(target, hits, limit)
	if !ok {
		return false
	}
	raw, err := json.Marshal(b)
	if err != nil || ctx.SetAnchor(key, string(raw)) != nil {
		return false
	}
	return ctx.OverridePipeline(map[string]any{nodes[0]: map[string]any{"max_hit": caps[0]}, nodes[1]: map[string]any{"max_hit": caps[1]}}) == nil
}
