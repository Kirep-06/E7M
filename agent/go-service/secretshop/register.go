// Package secretshop checks shelf rows and reports confirmed shop transactions.
package secretshop

import (
	"e7m/agent/go-service/pkg/maaregister"
	"e7m/agent/go-service/taskersink/userlog"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// Register registers the shop report and shelf checks.
func Register() {
	userlog.RegisterEntry("SecretShopStart", func() userlog.Reporter { return &report{} }, observeAction)
	maaregister.Recognition("SecretShopRememberRows", &shopScroll{remember: true})
	maaregister.Recognition("SecretShopOfferRow", &offerRow{})
	maaregister.Recognition("SecretShopScroll", &shopScroll{})
	maaregister.Recognition("SecretShopSameBottom", &sameBottom{})
	maaregister.Recognition("SecretShopStableTop", &stableShelf{})
	maaregister.Recognition("SecretShopStableBottom", &stableShelf{bottom: true})
}

func observeAction(ctx *maa.Context, d maa.NodeActionDetail) {
	if d.Name != "SecretShopStart" {
		if p := priceFor(d.Name); p != nil {
			price := p.match(ctx, d)
			userlog.Update(ctx, d.TaskID, func(owner userlog.Reporter) userlog.Message {
				if r, ok := owner.(*report); ok {
					r.price = price
				}
				return nil
			})
		}
		return
	}
	if ctx == nil {
		return
	}
	node, err := ctx.GetNode("__SecretShopRefresh")
	if err != nil {
		log.Warn().Err(err).Str("component", "SecretShop").Msg("cannot read refresh limit")
		return
	}
	if node != nil && node.MaxHit != nil {
		userlog.Update(ctx, d.TaskID, func(owner userlog.Reporter) userlog.Message {
			if r, ok := owner.(*report); ok {
				r.limit = *node.MaxHit
			}
			return nil
		})
	}
}
