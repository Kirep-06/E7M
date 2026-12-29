package exploration

// EAB's battle_reward_controls pairs a pill with an icon within 24 px of
// its centre. This identifies the column only. The input still uses ±2 px.
const rewardColumnRadius = 24

// RewardEdge is the active pill's left cap, not its centre. The event and
// victory captures both place it at x=534 for the column centred at x=640.
// The event's single card also has a fixed Continue control below it.
func (f *frame) rewardTarget(label, icon box, edges []box, next, card box) evidence {
	if f.invalid || label == (box{}) || icon == (box{}) {
		return evidence{}
	}
	x, y := center(label)
	ix, _ := center(icon)
	var edge box
	for _, e := range edges {
		cx := e[0] + 106
		if abs(x-cx) > rewardColumnRadius || !inside(box{e[0], e[1], 212, e[3]}, x, y) {
			continue
		}
		gap := e[1] - icon[1] - icon[3]
		if edge != (box{}) || abs(ix-cx) > rewardColumnRadius || gap < 180 || gap > 280 {
			f.invalid = true
			return evidence{}
		}
		edge = e
	}
	if edge == (box{}) {
		return evidence{}
	}
	refs := []box{label, icon, edge}
	if next != (box{}) {
		if card == (box{}) {
			return evidence{}
		}
		// The Continue template starts 16 px below the full control's top.
		nx, _ := center(next)
		cx, _ := center(card)
		gap := next[1] - 16 - card[1] - card[3]
		contains := func(b box) bool {
			return card[0] < b[0] && card[1] < b[1] && b[0]+b[2] < card[0]+card[2] && b[1]+b[3] < card[1]+card[3]
		}
		if !contains(icon) || !contains(box{edge[0], edge[1], 212, edge[3]}) || !contains(label) || abs(nx-cx) > 8 || gap < 65 || gap > 85 || abs(edge[0]+106-nx) > 8 {
			f.invalid = true
			return evidence{}
		}
		refs = append(refs, next, card)
	}
	return evidence{Box: label, Refs: refs}
}

func (a evidence) sameRankCard(step string, b evidence) bool {
	count := 3
	if step == "EventRank" {
		count = 5
	} else if step != "BattleRank" {
		return false
	}
	if len(a.Refs) != count || len(b.Refs) != count || a.Refs[0] != a.Box || b.Refs[0] != b.Box {
		return false
	}
	for i := range a.Refs {
		if a.Refs[i] == (box{}) || b.Refs[i] == (box{}) {
			return false
		}
	}
	ax, _ := center(a.Refs[1])
	bx, _ := center(b.Refs[1])
	return abs(ax-bx) <= rewardColumnRadius
}

// EAB checks other icon types in this column, including class tickets. Keep
// the global uniqueness check on the requested icon and narrow only the veto.
func (f *frame) battleReward(label box, marker string, buttons []box) evidence {
	p := f.rewardTarget(label, f.find(marker), buttons, box{}, box{})
	if p.Box == (box{}) {
		return evidence{}
	}
	other := "BattleLootIcon"
	if marker == other {
		other = "BattleRankIcon"
	}
	region := box{p.Refs[2][0] + 106 - 55, 205, 110, 95}
	if f.read(other, region) != nil {
		f.invalid = true
		return evidence{}
	}
	overrides := make(map[string]any)
	for _, name := range []string{"Ticket", "TicketClassKnight", "TicketClassWarrior", "TicketClassThief", "TicketClassSoulWeaver", "TicketClassRanger", "TicketClassMage", "TicketClassAll"} {
		overrides[prefix+name] = map[string]any{"roi": region}
	}
	if f.recognize(prefix+"TicketIcon", overrides) != nil || f.invalid {
		f.invalid = true
		return evidence{}
	}
	return p
}
