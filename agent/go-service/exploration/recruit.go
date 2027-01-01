package exploration

var roles = [4]string{"Knight", "Warrior", "SoulWeaver", "Thief"}
var elements = map[string]string{
	"ShadowRose": "Dark", "Ras": "Fire", "Arowell": "Light", "Wukong": "Forest",
	"Helga": "Forest", "Montmorancy": "Ice", "Coli": "Ice",
	"Destina": "Forest", "Lisette": "Light", "SaviorAdin": "Light", "Jenua": "Fire", "RhiannaLuciella": "Dark",
}

func substitute(role int, id string) string {
	if id == "RhiannaLuciella" {
		return "SaviorAdin"
	}
	return [4]string{"ShadowRose", "Wukong", "Destina", "Jenua"}[role]
}

// Gold must span the top, bottom and left edge of this card. Stars inside
// the illustration and a neighboring selection do not prove identity.
func (f *frame) gold(b box) bool {
	x, y, w, h := b[0], b[1], b[2], b[3]
	if x < 8 || y < 9 || x+w > 1280 || y+h+10 > 720 {
		return false
	}
	for i, a := range []box{{x + 25, y - 8, w - 50, 18}, {x + 25, y + h - 9, w - 50, 19}, {x - 8, y + 10, 26, h - 20}} {
		width, height := a[2], a[3]
		if i == 2 {
			width, height = height, width
		}
		hit := 0
		for j := 0; j < width; j++ {
			for t := 0; t < height; t++ {
				dx, dy := j, t
				if i == 2 {
					dx, dy = t, j
				}
				r, g, b := f.rgb(a[0]+dx, a[1]+dy)
				if r >= 150 && g > b && r-b > r/10 && 3*(g-b) >= r-b && 3*(g-r) <= r-b {
					hit++
					break
				}
			}
		}
		if 4*hit < 3*width {
			return false
		}
	}
	return true
}
func (f *frame) team(k string, s *journal) evidence {
	if !f.has("TeamBack") || !f.has("TeamEntry") && !f.has("TeamDim") {
		return evidence{}
	}
	buttons := f.all("RecruitCard")
	slot := -1
	var next box
	for i, d := range []string{"0", "1", "2", "3"} {
		done := f.has("Done"+d) && f.has("Rehire"+d)
		var button box
		for _, b := range buttons {
			if abs(b[0]-156-280*i) < 22 {
				if button != (box{}) {
					return evidence{}
				}
				button = b
			}
		}
		if done == (button != box{}) || !done && !f.has("Slot"+d) {
			return evidence{}
		}
		if !done && slot < 0 {
			slot = i
			next = button
		}
	}
	if s.CostFailed {
		if k == "CostFailed" && slot == s.Slot && s.Request != nil && s.Request.Step == "CostReturn" {
			p := mark()
			p.Box = next
			p.Role = slot + 1
			return p
		}
		return evidence{}
	}
	if k == "Join" && slot < 0 && f.active() {
		return tap(f.find("TeamEntry"))
	}
	if k == "OpenSlot" && slot >= 0 && slot >= s.Slot && s.Hired&(1<<slot) == 0 {
		s.Slot = slot
		s.Swipes = 0
		s.Choice = box{}
		return evidence{Box: next, Value: slot}
	}
	return evidence{}
}

// Search exhaustion and a selected but disabled hire are distinct paths.
func (s journal) searching(step string) bool {
	if s.Choice != (box{}) {
		return false
	}
	switch step {
	case "ScrollForward":
		return s.Swipes >= 0 && s.Swipes < 8
	case "ScrollBack":
		return s.Swipes >= 8 && s.Swipes < 24
	case "Fallback":
		return s.Swipes == 24
	}
	return false
}

func (f *frame) recruit(k string, c settings, s *journal) evidence {
	if f.has("Modal") {
		return evidence{}
	}
	id := s.Party[s.Slot]
	elem := elements[id]
	if elem == "" {
		return evidence{}
	}
	switch k {
	case "ContractCard", "ChooseTheme":
		if !f.has("Choose") && !f.has("ChooseDim") {
			break
		}
		lit := f.light(box{50, 140, 45, 140})
		if k == "ContractCard" && lit < 70 && !f.active() {
			return tap(f.find("Contract"))
		}
		if k == "ChooseTheme" && lit > 80 && f.active() && f.has("Choose") && f.has("SelectedContract") {
			return tap(f.find("Choose"))
		}
	case "Hire", "CostReturn":
		// EAB bot.py:_wait_recruit_action. Never turn an exhausted search
		// into a cost failure. The caller checks three consecutive frames.
		if s.Choice == (box{}) || f.has("FilterOpen") {
			return evidence{}
		}
		portraits, valid := f.recruitCopies(id, s.Choice)
		if !valid {
			return evidence{}
		}
		selected := f.selectedCopy(portraits, s.Choice)
		if selected == (box{}) {
			return evidence{}
		}
		// The recruit button shares EAB's caption-free action_frame.
		active := f.maskedButton(box{930, 615, 320, 90}, 300, 64, 18, 6, restRefs.exit)
		if k == "Hire" {
			if active == (box{}) {
				return evidence{}
			}
			slot := s.Slot
			s.Hired |= 1 << slot
			s.Slot = min(3, s.Slot+1)
			return evidence{Box: active, Kind: id, Role: slot + 1, Choices: []box{selected}}
		}
		if active != (box{}) {
			return evidence{}
		}
		return s.costReturn(c.Fallback, selected, f.find("RecruitBack"))
	case "OpenSlot", "Join", "CostFailed":
		return f.team(k, s)
	case "SelectElement", "CloseFilter":
		if !f.has("FilterOpen") {
			break
		}
		for _, name := range []string{"Fire", "Dark", "Light", "Forest", "Ice"} {
			if name != elem && f.has(name+"2") {
				return evidence{}
			}
		}
		plain, lit := f.find(elem+"1"), f.find(elem+"2")
		if k == "SelectElement" && lit == (box{}) {
			return evidence{Box: plain, Kind: elem, Role: s.Slot + 1}
		}
		if k == "CloseFilter" && lit != (box{}) && plain == (box{}) {
			panel := f.find("FilterPanel")
			if panel == (box{}) {
				return evidence{}
			}
			return evidence{Box: point(960, 590), Kind: elem, Role: s.Slot + 1, Refs: []box{lit, panel}}
		}
	default:
		filter := f.recruitFilter()
		if filter == (box{}) || f.has("FilterOpen") || !f.has("List"+roles[s.Slot]) || !f.has("RecruitButton") && !f.has("RecruitActive") {
			break
		}
		if k == "FilterList" {
			return evidence{Box: filter, Kind: id, Role: s.Slot + 1}
		}
		portraits, valid := f.recruitCopies(id, box{})
		if !valid {
			return evidence{}
		}
		if len(portraits) > 0 {
			if k == "PickHero" {
				s.Choice = firstCopy(portraits)
				return evidence{Box: s.Choice, Kind: id, Role: s.Slot + 1}
			}
			return evidence{}
		}
		if !s.searching(k) {
			break
		}
		if k != "Fallback" {
			s.Swipes++
			return evidence{Box: point(900, 335), Kind: id, Role: s.Slot + 1, Refs: []box{filter}, Picture: f.sample(box{350, 78, 890, 515})}
		}
		if c.Fallback {
			other := substitute(s.Slot, id)
			if other != id && f.has("RecruitBack") {
				s.Party[s.Slot] = other
				return evidence{Box: f.find("RecruitBack"), Kind: id, Role: s.Slot + 1}
			}
		}
	}
	return evidence{}
}

func (s *journal) costReturn(fallback bool, selected, back box) evidence {
	if selected == (box{}) || back == (box{}) || s.Choice == (box{}) || s.CostFailed {
		return evidence{}
	}
	id := s.Party[s.Slot]
	other := substitute(s.Slot, id)
	s.CostFailed = !fallback || other == id
	if !s.CostFailed {
		s.Party[s.Slot] = other
	}
	return evidence{Box: back, Kind: id, Role: s.Slot + 1, Choices: []box{selected}}
}
