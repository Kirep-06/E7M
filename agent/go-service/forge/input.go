package forge

import (
	"image"
	"image/color"
	"strings"
	"time"

	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// 纯 Pipeline 条件直接识别。任务状态在此读取，结算保留业务等稳。
type input struct{}

type operation struct {
	check  string
	risk   recogtarget.Risk
	freeze maa.Rect
}

var actions = map[string]operation{
	"__ForgeOpenFull":     {check: "ForgeFull", risk: recogtarget.RiskNormal},
	"__ForgeOpenBox":      {check: "ForgeSaleDue", risk: recogtarget.RiskNormal},
	"__ForgeSell":         {check: "ForgeBoxDue", risk: recogtarget.RiskIrreversible},
	"__ForgeClaim":        {check: "ForgeClaimable", risk: recogtarget.RiskIrreversible},
	"__ForgeFever":        {check: "ForgeFeverInterval", risk: recogtarget.RiskIrreversible},
	"__ForgeOpenSkills":   {check: "ForgeFreshHints", risk: recogtarget.RiskNormal},
	"__ForgeUpgrade":      {check: "ForgeStableCards", risk: recogtarget.RiskIrreversible},
	"__ForgeFinishSkills": {check: "ForgeTimeUp", risk: recogtarget.RiskNormal},
	"__ForgeCloseSkills":  {check: "ForgeChecked", risk: recogtarget.RiskNormal},
	"__ForgeOpenGate":     {check: "ForgeCanChallenge", risk: recogtarget.RiskNormal},
	"__ForgeStartBattle":  {risk: recogtarget.RiskIrreversible},
	"__ForgeWin":          {risk: recogtarget.RiskIrreversible, freeze: maa.Rect{302, 298, 680, 157}},
	"__ForgeLoss":         {check: "ForgeLost", risk: recogtarget.RiskIrreversible, freeze: maa.Rect{447, 321, 399, 80}},
}

type proposal struct {
	state      memory
	target     maa.Rect
	anchor     maa.Rect
	questCount string
	arrow      bool
}

// 时间戳用于原 FEVER 限频，两次读取允许时刻不同。其他业务字段必须属于同一笔。
func sameProposal(a, b proposal) bool {
	a.state.FeverAt = b.state.FeverAt
	// 卡片补位会改变列或标题。只有各张卡同步平移且通过本次位置复核才可沿用。
	if a.state.Stable.sameCards(b.state.Stable) {
		a.state.Stable = b.state.Stable
	}
	return a.state == b.state && a.questCount == b.questCount && a.arrow == b.arrow
}

// 技能页在进入升级候选前已有稳定观察。首拍、末拍虽各自未超界，
// 三拍仍可能持续向同一方向移动。
func (op operation) compare(before memory) func(proposal, proposal) bool {
	if op.check != "ForgeStableCards" {
		return sameProposal
	}
	return func(first, last proposal) bool {
		boxes := []maa.Rect{before.Stable.priceBox(), first.anchor, last.anchor}
		return !recogtarget.Moving(boxes) && sameProposal(first, last)
	}
}

func (p page) sameCards(q page) bool {
	if p.Count == 0 || q.Count == 0 || (p.Target == 0) != (q.Target == 0) {
		return false
	}
	if p.Target != 0 {
		p.Target -= p.First
		q.Target -= q.First
	}
	p.First, q.First = 0, 0
	p.PriceTop, q.PriceTop = 0, 0
	return p == q
}

// 只在对应来源已核实后定位前景，边缘被截断的轮廓不能充当实际目标框。
func markBounds(img image.Image, area image.Rectangle, marked func(color.RGBA) bool) (maa.Rect, bool) {
	if img == nil || !area.In(img.Bounds()) || area.Empty() {
		return maa.Rect{}, false
	}
	bounds := image.Rectangle{Min: area.Max, Max: area.Min}
	for y := area.Min.Y; y < area.Max.Y; y++ {
		for x := area.Min.X; x < area.Max.X; x++ {
			if !marked(pixel(img, x, y)) {
				continue
			}
			bounds.Min.X = min(bounds.Min.X, x)
			bounds.Min.Y = min(bounds.Min.Y, y)
			bounds.Max.X = max(bounds.Max.X, x+1)
			bounds.Max.Y = max(bounds.Max.Y, y+1)
		}
	}
	if bounds.Empty() || !bounds.In(area.Inset(1)) {
		return maa.Rect{}, false
	}
	return maa.Rect{bounds.Min.X, bounds.Min.Y, bounds.Dx(), bounds.Dy()}, true
}

func region(b maa.Rect) image.Rectangle {
	return image.Rect(b[0], b[1], b[0]+b[2], b[1]+b[3])
}

func questAnchor(img image.Image, target maa.Rect) (maa.Rect, bool) {
	b, ok := markBounds(img, image.Rect(983, 70, 1048, 141), func(c color.RGBA) bool { return c.G < 140 })
	return b, ok && region(target).In(region(b))
}

// 在箱页标题和“一键出售”模板之外，核对文字两侧的按钮底色，拒绝灰态。
func sellEnabled(img image.Image) bool {
	if img == nil || !image.Rect(548, 610, 732, 637).In(img.Bounds()) {
		return false
	}
	for _, left := range []int{548, 700} {
		brown := 0
		for y := 610; y < 637; y++ {
			for x := left; x < left+32; x++ {
				c := pixel(img, x, y)
				if c.R > 40 && c.R < 137 && c.R > c.G && c.G > c.B {
					brown++
				}
			}
		}
		if brown <= 650 {
			return false
		}
	}
	return true
}

// 挑战和胜利确认的 only_rec 只提供文字语义。在原按钮中测量两字亮色笔画的实际外框。
func buttonLabel(img image.Image, roi maa.Rect) (maa.Rect, bool) {
	b, ok := markBounds(img, region(roi), func(c color.RGBA) bool { return min(c.R, c.G, c.B) > 175 })
	center := image.Pt(roi[0]+roi[2]/2, roi[1]+roi[3]/2)
	return b, ok && b[2] > b[3] && center.In(region(b))
}

// 补点已在公共组件内取新图。这里只读原笔依据，不再次消费技能提示或修改库存。
func (s memory) retryCheck(name string, img image.Image, text func(string) string) bool {
	switch name {
	case "ForgeSaleReady":
		return s.SaleReady
	case "ForgeSameHints":
		return s.Arrow == (text("ForgeUpgradeArrow") != "") && s.NewSeen == (text("ForgeUpgradeNew") != "") && s.Gate == (text("ForgeGate") != "")
	case "ForgeSamePanel":
		return s.Stable.sameCards(inspect(img))
	}
	return false
}

// 战败按钮在“返回”文字上方，右侧另有重战。只接受旧落点内的左向箭头。
// 按实际箭头框的上中下三段确认方向，原点击区中心须仍落在箭头上。
func returnArrow(img image.Image) (maa.Rect, bool) {
	b, ok := markBounds(img, image.Rect(560, 493, 604, 537), func(c color.RGBA) bool { return c.G > 175 })
	if !ok || !image.Pt(581, 515).In(region(b)) || b[2] >= b[3] {
		return maa.Rect{}, false
	}
	left, right := b[0]+b[2]/4, b[0]+b[2]*3/4
	for i, y := range []int{b[1] + b[3]/5, b[1] + b[3]/2, b[1] + b[3]*4/5} {
		if (pixel(img, left, y).G > 175) != (i == 1) || (pixel(img, right, y).G > 175) != (i != 1) {
			return maa.Rect{}, false
		}
	}
	return b, true
}

func (op operation) evaluate(a *maa.CustomRecognitionArg, before memory, text func(string) string) (proposal, bool) {
	p := proposal{state: before, target: a.Roi, anchor: a.Roi}
	if op.check == "ForgeFull" {
		// 只读来源的满箱标记已经达标，清掉前一批可能留存的数量。
		p.state.SaleStock, p.state.SaleCapacity = 0, 0
		p.state.SaleReady = true
		return p, true
	}
	if op.check == "ForgeBoxDue" {
		return p, before.SaleReady && sellEnabled(a.Img)
	}
	// 挑战和确认用最后一拍的真实字框。战败仍由原生固定 target 点击。
	if op.check == "" {
		b, ok := buttonLabel(a.Img, a.Roi)
		p.anchor, p.target = b, b
		return p, ok
	}
	if op.check == "ForgeLost" {
		b, ok := returnArrow(a.Img)
		if !ok {
			return p, false
		}
		p.anchor = b
	}
	tracked := func(name string) string {
		value := text(name)
		switch name {
		case "ForgeQuestCount":
			p.questCount = value
		case "ForgeUpgradeArrow":
			p.arrow = value != ""
		}
		return value
	}
	frame := *a
	frame.CustomRecognitionName = op.check
	box, ok := p.state.check(&frame, tracked)
	p.target = box
	if ok && op.check == "ForgeSaleDue" {
		p.state.SaleReady = true
		p.state.SaleStock, p.state.SaleCapacity = p.state.Stock, p.state.Capacity
	}
	if op.check == "ForgeLost" {
		p.target = p.anchor
	}
	if ok && op.check == "ForgeClaimable" {
		p.anchor, ok = questAnchor(a.Img, box)
		if !ok {
			p.state = before
		}
	}
	if op.check == "ForgeStableCards" {
		// 每拍对照稳定观察，公共 Verify 另核首拍和末拍。三对都通过才满足全段极差。
		current := p.state.Stable
		ok = current.Target > 0 && current.priceBox() == box && before.Stable.sameCards(current) &&
			recogtarget.WithinDrift(op.risk, before.Stable.priceBox(), box)
		// 原生点击仍在价签中央的 50×16 内框，位置跟随末拍。
		p.target = maa.Rect{box[0], box[1] + box[3]/2 - 8, 50, 16}
	}
	if op.check == "ForgeTimeUp" && ok {
		p.state.Stable = inspect(a.Img)
		ok = p.state.Stable.Count > 0
	}
	if ok && op.check == "ForgeFreshHints" {
		p.state.Arrow = p.arrow
	}
	return p, ok
}

// 部分未命中也是必要的只读观察（例如库存未满、技能刚补位或挑战资格失效）。
// 只允许首帧正常未命中时保留它们，复拍撤销永远不提交任何一帧。
func retainObservation(name string) bool {
	switch name {
	case "ForgeFeverInterval", "ForgeSaleDue", "ForgeFreshHints", "ForgeCanChallenge", "ForgeTimeUp", "ForgeStableCards", "ForgeChecked":
		return true
	}
	return false
}

func (*input) Run(ctx *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || a == nil || a.Img == nil {
		return nil, false
	}
	name, retry := strings.CutPrefix(a.CurrentTaskName, "__ForgeRetry")
	if retry {
		return retryInput(ctx, a, "__Forge"+name)
	}
	if !recogtarget.RoundAvailable(a.TaskID) {
		return nil, false
	}
	op, ok := actions[a.CurrentTaskName]
	if !ok {
		return nil, false
	}
	before, ok := loadMemory(ctx)
	if !ok {
		return nil, false
	}
	checkingQuest := op.check == "ForgeClaimable"
	if checkingQuest && !before.questDue(time.Now().UnixMilli()) {
		return nil, false
	}
	source := a.CurrentTaskName + "Source"
	var observed *memory
	var firstID int64
	var opened memory
	var boxCount string
	read := func(img image.Image) (proposal, maa.Rect, bool) {
		// 库存达标或满仓只需一次。临发仍须重认同一首页、保管箱入口及无遮挡。
		name := source
		if firstID != 0 && opened.SaleReady {
			name = "__ForgeOpenBoxSource"
		}
		d, err := ctx.RunRecognition(name, img)
		// 只用正常首页轮询划分充能轮次。单帧漏识别、遮挡和离开首页不清次数。
		if name == "__ForgeFeverSource" && firstID == 0 && before.FeverClicks > 0 && err == nil && d != nil && !d.Hit {
			clear, homeKnown := readFrame(ctx, img, "__ForgeFeverHome")
			charged, chargeKnown := readFrame(ctx, img, "ForgeCharged")
			if homeKnown && clear != "" && chargeKnown && charged == "" {
				next := before
				if next.FeverMissing {
					next.FeverClicks = 0
				}
				next.FeverMissing = next.FeverClicks > 0
				observed = &next
			}
		}
		if err != nil || d == nil || !d.Hit || d.ID <= 0 || d.ID == firstID || d.Name != name {
			return proposal{}, maa.Rect{}, false
		}
		if name == "__ForgeStartBattleSource" {
			incomplete, err := ctx.RunRecognition("ForgeIncomplete", img)
			if err != nil || incomplete == nil || incomplete.Hit {
				return proposal{}, maa.Rect{}, false
			}
		}
		selected, err := recogtarget.SelectDetail(ctx, name, d)
		if err != nil || selected == nil || selected.Box != d.Box {
			return proposal{}, maa.Rect{}, false
		}
		if firstID != 0 && opened.SaleReady {
			return proposal{state: opened, anchor: d.Box, target: d.Box}, d.Box, true
		}
		frame := *a
		frame.Img, frame.Roi = img, d.Box
		if checkingQuest && firstID == 0 {
			checked := before
			checked.QuestAt = time.Now().UnixMilli()
			observed = &checked
		}
		valid := true
		p, hit := op.evaluate(&frame, before, func(name string) string {
			v, known := readFrame(ctx, img, name)
			valid = valid && known
			return v
		})
		if !valid {
			return proposal{}, maa.Rect{}, false
		}
		if firstID == 0 {
			firstID = d.ID
			if hit && (op.check == "ForgeSaleDue" || op.check == "ForgeFull") {
				opened = p.state
			}
			if checkingQuest && !hit {
				p.state.QuestAt = observed.QuestAt
				observed = &p.state
			}
			if !hit && retainObservation(op.check) {
				observed = &p.state
			}
		}
		if hit && op.check == "ForgeBoxDue" {
			// 只在当前帧读取一次，供售后判断，不作为出售条件。
			boxCount, _ = readFrame(ctx, img, "ForgeBoxCount")
		}
		return p, p.anchor, hit
	}
	var last proposal
	if op.check == "ForgeFeverInterval" || op.check == "ForgeClaimable" {
		// 狂热与领奖在点击前复拍，领奖还需核对同一任务和进度。
		last, _, ok = recogtarget.VerifySeries(ctx, a, op.risk, read, sameProposal, func() image.Image { return recogtarget.FreshImage(ctx.GetTasker()) })
	} else if op.freeze == (maa.Rect{}) {
		last, _, ok = read(a.Img)
	} else {
		last, _, ok = recogtarget.VerifySeries(ctx, a, op.risk, read, sameProposal, func() image.Image { return settledFrame(ctx, op.freeze) })
	}
	if !ok && observed == nil {
		return nil, false
	}
	task := ctx.GetTasker()
	current, loaded := loadMemory(ctx)
	if !loaded || current != before || task == nil || task.Stopping() {
		return nil, false
	}
	guard := *a
	guard.CustomRecognitionName = op.check
	if !ok {
		observed.save(ctx, &guard, before)
		return nil, false
	}
	if checkingQuest {
		last.state.QuestAt = time.Now().UnixMilli()
	}
	if op.check == "ForgeBoxDue" {
		last.state.submitSale(boxCount)
	}
	if !last.state.save(ctx, &guard, before) || task.Stopping() {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: last.target}, true
}

// retryInput 仅检查当前截图，同一笔的库存、技能与战果沿用首击保存的依据。
// 不能重新调用 save 或 submitSale。
func retryInput(ctx *maa.Context, a *maa.CustomRecognitionArg, name string) (*maa.CustomRecognitionResult, bool) {
	source := name + "Source"
	d, err := ctx.RunRecognition(source, a.Img)
	if err != nil || d == nil || !d.Hit || d.Name != source {
		return nil, false
	}
	state, ok := loadMemory(ctx)
	if !ok {
		return nil, false
	}
	box := d.Box
	switch name {
	case "__ForgeSell":
		text, known := readFrame(ctx, a.Img, "ForgeBoxCount")
		stock, capacity := fraction(text)
		ok = known && capacity > 0 && stock == state.SaleStock && capacity == state.SaleCapacity && sellEnabled(a.Img)
	case "__ForgeUpgrade":
		cards := inspect(a.Img)
		ok = cards.Target > 0 && cards.PriceHeight > 0 && cards.sameCards(state.Stable) && cards.priceBox() == box
		box = maa.Rect{box[0], box[1] + box[3]/2 - 8, 50, 16}
	case "__ForgeWin", "__ForgeStartBattle":
		box, ok = buttonLabel(a.Img, box)
	case "__ForgeLoss":
		box, ok = returnArrow(a.Img)
	default:
		return nil, false
	}
	if !ok {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: box}, true
}

// 保留原结算页的 300ms 区域等稳，末拍必须位于等稳之后。
func settledFrame(ctx *maa.Context, region maa.Rect) image.Image {
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return nil
	}
	if err := ctx.WaitFreezes(300*time.Millisecond, &region, &maa.WaitFreezesParam{Target: maa.NewTargetRect(region), RateLimit: 300 * time.Millisecond}); err != nil || task.Stopping() {
		return nil
	}
	return recogtarget.FreshImage(task)
}
