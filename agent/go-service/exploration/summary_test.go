package exploration

import "testing"

func TestScoreOnlySkipsCountAfterDefeat(t *testing.T) {
	s := journal{Defeat: true, Clears: 1}
	unreadable := func() int { t.Fatal("count read after confirmed defeat"); return -1 }
	if n, ok := s.score(unreadable); !ok || n != -1 || s.Success {
		t.Fatal("expected an uncredited defeat")
	}
	if _, ok := s.score(unreadable); ok || !s.credit() || s.Clears != 1 {
		t.Fatal("duplicate or credited defeat")
	}
	if _, ok := s.score(func() int { return -1 }); ok || s.Settled {
		t.Fatal("unknown cold summary accepted")
	}
	if _, ok := s.score(func() int { return 3 }); !ok || !s.credit() || s.Clears != 2 {
		t.Fatal("verified clear lost")
	}
}
