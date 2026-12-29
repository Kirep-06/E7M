package arena

import (
	"bytes"
	"encoding/json"
	"image"
	"image/png"
	"os"
	"slices"
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// The roster and refresh button can stay identical while a row turns gold.
// Verify calls this same pure source on both frames, before saving any rows.
func TestRefreshSourceRejectsNewChoice(t *testing.T) {
	nodes := map[string]struct {
		Recognition string
		AnyOf       []any             `json:"any_of"`
		AllOf       []json.RawMessage `json:"all_of"`
	}{}
	for _, file := range []string{"Flow", "Recognition"} {
		data, err := os.ReadFile("../../../assets/resource/pipeline/Arena/" + file + ".json")
		if err != nil {
			t.Fatal(err)
		}
		if err := json.Unmarshal(data, &nodes); err != nil {
			t.Fatal(err)
		}
	}
	source := nodes["__ArenaRefreshSource"]
	var veto struct {
		Kind  string                `json:"custom_recognition"`
		Param struct{ Node string } `json:"custom_recognition_param"`
	}
	if source.Recognition != "And" || len(source.AllOf) != 3 ||
		string(source.AllOf[0]) != `"__ArenaCanRefresh"` || string(source.AllOf[1]) != `"__ArenaListClear"` ||
		json.Unmarshal(source.AllOf[2], &veto) != nil || veto.Kind != "NotMatched" || veto.Param.Node != "__ArenaChoiceVisible" {
		t.Fatal("refresh must exclude every visible choice on the final frame")
	}
	for name, conflicts := range map[string][]string{
		veto.Param.Node:           {"__ArenaSelectionVisible", "__ArenaCanFirst", "__ArenaCanSecond", "__ArenaCanThird"},
		"__ArenaSelectionVisible": {"__ArenaSelected1", "__ArenaSelected2", "__ArenaSelected3", "__ArenaChallenge"},
	} {
		for _, conflict := range conflicts {
			if nodes[name].Recognition != "Or" || !slices.Contains(nodes[name].AnyOf, any(conflict)) {
				t.Errorf("%s does not reject %s", name, conflict)
			}
		}
	}
}

func TestNPCNameAtSameBadge(t *testing.T) {
	badge := maa.Rect{309, 180, 29, 29}
	read := func(name string) image.Image {
		f, err := os.Open("../../../tests/E7MTestset/ADB/Default/Arena/" + name + ".png")
		if err != nil {
			t.Fatal(err)
		}
		defer f.Close()
		img, err := png.Decode(f)
		if err != nil {
			t.Fatal(err)
		}
		return img
	}
	selected := read("Selected")
	first := npcName(read("Npc"), badge)
	if len(first) == 0 || !bytes.Equal(first, npcName(selected, badge)) {
		t.Fatal("选中金边不应改变同一 NPC 名称")
	}
	for _, name := range []string{"OtherNpc", "Zero"} {
		if other := npcName(read(name), badge); len(other) == 0 || bytes.Equal(first, other) {
			t.Fatal("同一行同徽标不得代替原对手", name)
		}
	}
	if npcName(selected, maa.Rect{}) != nil || npcName(nil, badge) != nil {
		t.Fatal("缺少有效来源")
	}
	near := bytes.Clone(first)
	near[len(near)/2] ^= 1
	var known [][]byte
	for i, name := range [][]byte{first, npcName(selected, badge), near, npcName(read("Zero"), badge), first} {
		sample := listSample{NPC: name}
		if !sample.rememberNPC(known) || sample.Identity != []int{1, 1, 1, 2, 1}[i] {
			t.Fatalf("第 %d 次重入错误分配 NPC 次数 %d", i, sample.Identity)
		}
		known = sample.Known
	}
	if sameTarget(listSample{NPC: first}, listSample{NPC: near}) {
		t.Fatal("近似名称只可并账，不得授权点击")
	}
	const challenge = "__ArenaNpcChallenge"
	d := &maa.RecognitionDetail{Name: challenge + "Source", Hit: true, CombinedResult: []*maa.RecognitionDetail{
		{CombinedResult: []*maa.RecognitionDetail{{Name: "__ArenaChallenge"}}},
		{Name: "__ArenaNpcPickSource", Box: badge}, {},
	}}
	a, ok := readTarget(challenge, selected, d, first)
	if !ok || !sameTarget(a, a) {
		t.Fatal("同一对手的挑战被拒绝")
	}
	if _, ok := readTarget(challenge, selected, d, nil); ok {
		t.Fatal("未记忆原对手")
	}
	if _, ok := readTarget(challenge, selected, d, npcName(read("OtherNpc"), badge)); ok {
		t.Fatal("不同对手使用相同挑战按钮")
	}
	d.CombinedResult[0].CombinedResult = append(d.CombinedResult[0].CombinedResult, &maa.RecognitionDetail{})
	if b, ok := readTarget(challenge, selected, d, first); !ok || sameTarget(a, b) {
		t.Fatal("挑战和再挑战不能作为同一次稳定观察")
	}
}

func TestMatchOpponents(t *testing.T) {
	// 每行各有 20 个亮点，交集分别为 13 和 12，覆盖原 Dice 65% 的等号及下界。
	row := []byte{0xff, 0xff, 0x0f, 0}
	atLimit := []byte{0xff, 0x1f, 0, 0x7f}
	below := []byte{0xff, 0x0f, 0, 0xff}
	before := names{row, row, row}
	for _, tc := range []struct {
		name          string
		before, after names
		same, fresh   bool
	}{
		{"no attach", names{}, before, false, false},
		{"missing row", before, names{row, nil, row}, false, false},
		{"invalid width", names{row, row, {1}}, before, false, false},
		{"empty masks", names{{0}, row, row}, names{{0}, row, row}, false, false},
		{"unchanged", before, before, true, false},
		{"at threshold", before, names{atLimit, row, row}, true, false},
		{"one replacement", before, names{row, below, row}, false, false},
		{"two replacements", before, names{below, row, below}, false, true},
		{"new group", before, names{below, below, below}, false, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			_, same := matchOpponents("ArenaSameOpponents", tc.before, tc.after)
			if sameTarget(listSample{Rows: tc.before}, listSample{Rows: tc.after}) != tc.same {
				t.Fatal("刷新前两次名单复核不一致")
			}
			_, fresh := matchOpponents("ArenaNewOpponents", tc.before, tc.after)
			if same != tc.same || fresh != tc.fresh {
				t.Fatalf("same=%v fresh=%v, want %v %v", same, fresh, tc.same, tc.fresh)
			}
		})
	}
}

func TestSelectionProgress(t *testing.T) {
	for _, rank := range []string{"First", "Second", "Third"} {
		t.Run(rank, func(t *testing.T) {
			o := &opponents{}
			observe := func(id int64, conflict, selected bool) bool {
				return o.observe(id, "__ArenaObserve"+rank, func(node string) (bool, bool) {
					switch node {
					case "__ArenaConflict" + rank + "Source":
						return conflict, true
					case "__ArenaSelectionVisible":
						if conflict {
							t.Fatal("conflict must take priority over a visible selection")
						}
						return selected, true
					default:
						t.Fatalf("unexpected node %s", node)
					}
					return false, false
				})
			}
			if observe(1, false, false) || !observe(1, false, true) || o.blocked(1) {
				t.Fatal("unchanged row or valid selection misclassified")
			}
			if !observe(1, true, true) || !observe(1, false, true) || !o.blocked(1) {
				t.Fatal("a later correct row must not release the original conflict")
			}
			if observe(2, false, false) || o.blocked(2) {
				t.Fatal("conflict leaked into another task")
			}
		})
	}
}

func TestSelectionUnknownAndCleanup(t *testing.T) {
	for i, status := range []maa.EventStatus{maa.EventStatusFailed, maa.EventStatusCancelled, maa.EventStatusSucceeded} {
		o := &opponents{}
		node := "__ArenaObserveFirst"
		if i == 2 {
			node = ""
		}
		if !o.observe(1, node, func(name string) (bool, bool) {
			return false, i == 1 && name == "__ArenaConflictFirstSource"
		}) || !o.blocked(1) || !o.blocked(0) {
			t.Fatal("unknown result or missing task identity allowed selection")
		}
		o.OnTaskerTask(nil, status, maa.TaskerTaskDetail{TaskID: 2})
		if !o.blocked(1) {
			t.Fatal("another task cleared conflict")
		}
		o.OnTaskerTask(nil, status, maa.TaskerTaskDetail{TaskID: 1})
		if o.blocked(1) {
			t.Fatalf("conflict retained after %v", status)
		}
	}
}
