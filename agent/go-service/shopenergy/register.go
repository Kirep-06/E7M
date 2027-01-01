// Package shopenergy verifies shop scrolls and reports missing shop targets.
package shopenergy

import (
	"e7m/agent/go-service/pkg/maaregister"
	"e7m/agent/go-service/taskersink/userlog"
	"github.com/rs/zerolog/log"
)

// Register binds the shop warnings to the purchase task only.
func Register() {
	maaregister.Action("ShopEnergyResetSearch", &resetSearch{})
	maaregister.Recognition("ShopEnergyScroll", &scroll{})
	userlog.RegisterEntry("ShopEnergy", func() userlog.Reporter { return report{} }, nil)
}

type report struct{}

func (report) Action(name string, starting bool) userlog.Message {
	if !starting {
		return nil
	}
	var key string
	switch name {
	case "__ShopEnergyMissingEntrance":
		key = "shopMissingEntrance"
	case "__ShopEnergyMissingGeneral":
		key = "shopMissingGeneral"
	case "__ShopEnergyMissingExchange":
		key = "shopMissingExchange"
	case "__ShopEnergyMissingFree":
		key = "shopMissingFree"
	case "__ShopEnergyMissingFriendship":
		key = "shopMissingFriendship"
	case "__ShopEnergyMissingConquest":
		key = "shopMissingConquest"
	default:
		return nil
	}
	log.Warn().Str("component", "ShopEnergy").Str("node", name).Msg("shop target or availability not found, skipping")
	return userlog.Message{{Text: userlog.Text(key), Style: "warn"}}
}

func (report) Finish(string, bool) userlog.Message { return nil }
