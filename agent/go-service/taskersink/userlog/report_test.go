package userlog

import (
	"reflect"
	"strings"
	"testing"
	"time"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestMilestones(t *testing.T) {
	for _, tc := range []struct {
		limit, until uint64
		want         []uint64
	}{
		{1, 1, nil}, {5, 5, []uint64{1, 2, 3, 4}},
		{13, 13, []uint64{2, 3, 4, 6, 7, 8, 10, 11, 12}},
		{100, 100, []uint64{10, 20, 30, 40, 50, 60, 70, 80, 90}},
		{0, 24, []uint64{10, 20}},
	} {
		var r report
		var got []uint64
		for n := uint64(0); n <= tc.until; n++ {
			if r.milestone(n, tc.limit) {
				got = append(got, n)
			}
			if r.milestone(n, tc.limit) {
				t.Fatal("duplicate threshold", n)
			}
		}
		if !reflect.DeepEqual(got, tc.want) {
			t.Errorf("limit %d: %v", tc.limit, got)
		}
	}
}

func TestShopReceipts(t *testing.T) {
	r := report{name: "SecretShop", limit: 5}
	r.confirmed("__SecretShopFresh")
	r.confirmed("__SecretShopConfirmRefresh")
	r.confirmed("__SecretShopFresh")
	r.confirmed("__SecretShopFresh")
	r.confirmed("__SecretShopBookPay")
	r.starting("__SecretShopDateExitPurchase")
	r.confirmed("__SecretShopPurchased")
	for _, item := range products {
		r.confirmed(item.payment)
		r.confirmed("__SecretShopPurchased")
		r.confirmed("__SecretShopPurchased")
	}
	if r.items != [3]int{5, 50, 50} || r.refreshed != 1 {
		t.Fatalf("unexpected totals %+v", r)
	}
	if strings.Count(r.summary(true, false, time.Now()), "data:image/png;base64,") != 3 {
		t.Error("missing product icons")
	}
}

func TestArenaResults(t *testing.T) {
	var r report
	r.starting("__ArenaQuickStart")
	r.starting("__ArenaQuickWon")
	r.starting("__ArenaQuickWon")
	r.starting("__ArenaPvpStart")
	r.starting("__ArenaEnableAuto")
	r.starting("__ArenaChanged")
	r.starting("__ArenaPvpStart")
	if r.starting("__ArenaEnableAuto") == "" {
		t.Error("missing new battle")
	}
	r.starting("__ArenaLost")
	r.starting("__ArenaAfterFirst")
	if r.wins != 1 || r.losses != 1 {
		t.Errorf("unexpected results %+v", r)
	}
}

func TestArenaFlagOffer(t *testing.T) {
	for _, name := range []string{"__ArenaBuyFriendship", "__ArenaBuySky"} {
		var r report
		r.starting(name)
		if r.wins+r.losses != 0 {
			t.Fatal("ticket purchase counted as battle")
		}
		r.starting("__ArenaWon")
		r.starting("__ArenaWon")
		if r.wins != 1 || r.losses != 0 {
			t.Fatal(name, r)
		}
	}
}

func TestRecovery(t *testing.T) {
	r := report{stage: "old"}
	r.starting("SceneWaitNetworkExit")
	if r.confirmed("__ScenePrivateRetryGone") != "" || !r.network {
		t.Error("premature recovery")
	}
	if r.confirmed("__ForgeHome") == "" || r.network {
		t.Error("missing recovery")
	}
	if r.starting("SceneWaitNetworkExit") == "" {
		t.Error("missing second warning")
	}
	r.confirmed("__EpisodeDateSeek")
	if r.stage != "" {
		t.Error("stale stage")
	}
}

func TestTaskOwnership(t *testing.T) {
	s := sink{tasks: make(map[int64]*report)}
	s.OnTaskerTask(nil, maa.EventStatusStarting, maa.TaskerTaskDetail{TaskID: 1, Entry: "OpenGameToHome"})
	child := maa.ContextTaskDetail{TaskID: 2, ContextEventDetail: maa.ContextEventDetail{ParentTaskID: 1}}
	s.OnContextTask(nil, maa.EventStatusStarting, child)
	if s.tasks[2] == nil || s.tasks[2] != s.tasks[1] {
		t.Fatal("missing parent")
	}
	s.OnContextTask(nil, maa.EventStatusSucceeded, child)
	if s.tasks[2] != nil || s.tasks[1].summary(true, false, time.Now()) != text("lobby") {
		t.Fatal("wrong startup result")
	}
	if s.tasks[1].summary(true, true, time.Now()) == text("lobby") {
		t.Fatal("cancelled task reported success")
	}
}

func TestSummaryLeaves(t *testing.T) {
	for _, tc := range []struct {
		task, node string
		end        bool
	}{
		{"AndroidOpenGame", "OpenGameToHome", true},
		{"AndroidOpenGame", "CloseGame", false},
		{"CloseGame", "CloseGame", true},
		{"SecretShop", "__SecretShopPurchased", false},
		{"SecretShop", "__SecretShopMarkRed", false},
		{"SecretShop", "__SecretShopRedAbove", true},
		{"SecretShop", "__SecretShopStopRed", true},
		{"SecretShop", "__SecretShopFinish", true},
		{"ArenaNpc", "__ArenaWon", false},
		{"ArenaNpc", "__ArenaFinish", true},
		{"ArenaPvp", "__ArenaDateFinish", true},
		{"ArtenaForge", "__ForgeFinishSkills", false},
		{"ArtenaForge", "__ForgeFinish", true},
		{"EpisodePush", "EpisodePreview", true},
		{"EpisodePush", "EpisodeNoEnergy", true},
		{"EpisodePush", "EpisodeDefeatStop", false},
	} {
		r := report{name: tc.task}
		if r.endsAt(tc.node) != tc.end {
			t.Errorf("%s: unexpected summary decision at %s", tc.task, tc.node)
		}
	}
}
