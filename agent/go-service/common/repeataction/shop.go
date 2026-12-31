package repeataction

import maa "github.com/MaaXYZ/maa-framework-go/v4"

// 商店只需要知道是否到达后继，不消费子识别详情。网络保持最高优先级。
// 开窗按原顺序找第一个正向目标，付款与确认则要求网络、黑屏和原窗全部未命中。
func shopObservation(name string, found bool, nodes []string) *maa.Recognition {
	if len(nodes) == 0 {
		return nil
	}
	if found {
		switch name {
		case "__SecretShopOpenRefresh", "__SecretShopBookBuy", "__SecretShopMedalBuy", "__SecretShopPointsBuy":
			// 保留原目标顺序。正常弹窗在第二项短路，全部未命中才会检查黑屏。
			refs := make([]maa.SubRecognitionItem, 0, len(nodes)+2)
			refs = append(refs, maa.Ref(networkVisible))
			for _, node := range nodes {
				refs = append(refs, maa.Ref(node))
			}
			return maa.RecOr(append(refs, maa.Ref(blackScreen))...)
		}
	} else if len(nodes) == 1 && nodes[0] == name {
		switch name {
		case "__SecretShopConfirmRefresh", "__SecretShopBookPay", "__SecretShopMedalPay", "__SecretShopPointsPay":
			return maa.RecOr(maa.Ref(networkVisible), maa.Ref(blackScreen), maa.Ref(name))
		}
	}
	return nil
}

func shopObserved(d *maa.RecognitionDetail, found bool, target string) bool {
	if d == nil || d.Algorithm != "Or" || d.Hit != found {
		return false
	}
	items := d.CombinedResult
	if len(items) < 2 || items[0] == nil || items[0].Name != networkVisible || items[0].Box != (maa.Rect{}) {
		return false
	}
	if found {
		return len(items) == 2 && items[1] != nil && items[1].Name == target && items[1].Box == d.Box && d.Box[2] > 0 && d.Box[3] > 0
	}
	return len(items) == 3 && items[1] != nil && items[1].Name == blackScreen && items[1].Box == (maa.Rect{}) && items[2] != nil && items[2].Name == target && items[2].Box == (maa.Rect{})
}

// 仅复用完整的 Or 未命中。v4.1.0 不填子项 Hit，必须核对顺序、名称和框。
func shopOpenPending(d *maa.RecognitionDetail, nodes []string) bool {
	if d == nil || d.Algorithm != "Or" || d.Hit || d.Box != (maa.Rect{}) || len(nodes) == 0 || len(d.CombinedResult) != len(nodes)+2 {
		return false
	}
	for i, item := range d.CombinedResult {
		if item == nil || item.Hit || item.Box != (maa.Rect{}) {
			return false
		}
		switch i {
		case 0:
			if item.Name != networkVisible {
				return false
			}
		case len(nodes) + 1:
			if item.Name != blackScreen {
				return false
			}
		default:
			if item.Name != nodes[i-1] {
				return false
			}
		}
	}
	return true
}
