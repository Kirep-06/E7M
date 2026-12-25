package episode

import "testing"

func TestDateResetsViewOnly(t *testing.T) {
	s := progress{Title: "old", LastRow: "old row", Completed: 7, Slides: 25, Reversals: 1, Unmoved: 1, Direction: 1, Warned: true, AutoClicked: true}
	fresh := s.resetView()
	if fresh != (progress{Completed: 7, Slides: 25, Reversals: 1}) || fresh.slide("fresh row", 1) {
		t.Fatal("日切重置了滑动预算或保留旧关状态", fresh)
	}
}
