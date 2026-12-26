package clearhitcount

import "e7m/agent/go-service/pkg/maaregister"

func Register() {
	maaregister.Action("ClearHitCount", &ClearHitCountAction{})
}
