package autoalt

import "e7m/agent/go-service/pkg/maaregister"

func Register() {
	maaregister.Action("AutoAltClickAction", &AutoAltClickAction{})
	maaregister.Action("AutoAltSwipeAction", &AutoAltSwipeAction{})
	maaregister.Action("AutoCtrlClickAction", &AutoCtrlClickAction{})
	maaregister.Action("AutoSwipeClickAction", &AutoSwipeClickAction{})
}
