// Embedded by match_review.py in the local HTML report. Keep screenshot evidence out of Git.
;(() => {
  const { results, changed, version, base: source } = /*RESULTS*/ {}
  const panel = document.createElement('section')
  panel.id = 'combination'
  panel.style.cssText = 'margin:7px 0;padding:9px 12px;background:#162633;border:1px solid #395462;border-radius:8px;overflow-wrap:anywhere'
  $('thresholdEdit').before(panel)
  const config = key => changed[key] ?? V[key]
  const status = (hit, fallback = '未执行') =>
    '<b style="color:' + (hit == null ? '#adbbcb' : hit ? '#83e7cc' : '#ffab85') + '">' +
    (hit == null ? fallback : hit ? '通过' : '未通过') + '</b>'

  function label(o, detail) {
    const roi = Array.isArray(o.roi) ? fmt(o.roi) : o.roi
    const score = detail?.score == null ? '' : ' · 得分 ' + detail.score
    switch (o.recognition) {
      case 'And': return '全部满足'
      case 'Or': return '任一满足'
      case 'TemplateMatch':
        return [].concat(o.template).join(' 或 ') + ' ≥ ' + o.threshold + score
      case 'ColorMatch':
        return (o.method === 40 ? 'HSV' : '颜色方法 ' + o.method) + ' ' + fmt(o.lower) + ' 至 ' +
          fmt(o.upper) + ' · 至少 ' + o.count + ' 像素' + (detail?.count == null ? '' : ' · 实测 ' + detail.count)
      case 'Custom':
        return o.custom_recognition === 'NotMatched' ? '排除 ' + o.custom_recognition_param.node : o.custom_recognition
      case 'OCR': return '文字匹配 ' + [].concat(o.expected ?? []).join(' 或 ')
      case 'DirectHit': return '直接定位 ' + roi
      default: return o.recognition
    }
  }

  function renderNode(ref, hit, detail, depth = 0) {
    const key = typeof ref === 'string' ? ref : ''
    const o = key ? config(ref) : ref
    const children = o.all_of ?? o.any_of ?? []
    const parts = children.map((child, index) => {
      const item = detail?.[index]
      return renderNode(child, item ? item.b != null : null, item?.d, depth + 1)
    })
    const name = key || o.sub_name
    const title = (name ? name + ' · ' : '') + label(o, detail)
    let head = (depth ? status(hit) + '　' : '') + esc(title)
    if (key && F[key]) {
      const path = source + F[key].replaceAll('\\', '/')
      head += ' <a target="_blank" href="' + esc(path) + '">源码 ↗</a>'
    }
    if (o.custom_recognition === 'NotMatched') {
      const target = o.custom_recognition_param.node
      parts.push('<details><summary>查看排除条件配置</summary><pre>' +
        esc(JSON.stringify(config(target), null, 2)) + '</pre></details>')
    }
    const body = parts.length ? '<div style="padding-left:14px;border-left:1px solid #446274">' + parts.join('') + '</div>' : ''
    return depth && body ? '<details><summary>' + head + '</summary>' + body + '</details>' : '<div>' + head + body + '</div>'
  }

  function render() {
    const keys = [...new Set(editing.map(x => x.node))]
    panel.hidden = !keys.length
    if (panel.hidden) return
    const current = z.cmp ? sampleView(z) : z
    const records = results[current.img]
    let content = '<small>识别节点 · ' + esc(version) + ' · MaaFramework 单帧实测 · 按原配置，不含阈值草稿或后续点击</small>'
    if (z.diamond) content += '<div>纯钻石为试算图。以下结果来自正式配置。</div>'
    for (const key of keys) {
      const [hit, detail] = records?.[key] ?? []
      const node = config(key)
      let missing = current.img ? '未验证' : '缺少截图'
      if (current.img && String(node.roi).startsWith('[Anchor]')) missing = '缺前序商品定位，未验证'
      const children = node.all_of ?? node.any_of ?? []
      const tags = children.map((ref, i) => {
        const o = typeof ref === 'string' ? config(ref) : ref
        const detailItem = detail?.[i]
        const title = typeof ref === 'string' ? ref : o.sub_name ||
          ({TemplateMatch:'模板',ColorMatch:'颜色',DirectHit:'定位',OCR:'文字'})[o.recognition] || o.recognition
        const count = detailItem?.d?.count
        const metric = count == null ? '' : ' ' + count + '/' + o.count
        return esc(title + metric) + ' ' + status(detailItem ? detailItem.b != null : null)
      })
      const extra = changed[key] && z.cmp && !JSON.stringify(node).includes(JSON.stringify(z.step))
        ? '<div style="color:#ffd194">旧模板已不在此节点中。上方模板分数仅供对照，下面显示现行节点。</div>' : ''
      const summary = '节点最终' + status(hit, missing) + '　' + esc(key) +
        (children.length ? '　' + label(node) + ' · ' + tags.join('　') : ' · 单项匹配')
      content += extra + '<details style="margin-top:4px"><summary style="cursor:pointer">' + summary +
        '</summary>' + renderNode(key, hit, detail) +
        '<small>未执行表示本次没有该子条件的返回记录。多模板、其他位置或其他分支命中也可能使节点通过。</small></details>'
    }
    panel.innerHTML = content
  }

  const original = drawEditor
  drawEditor = function (...args) {
    original(...args)
    render()
  }
})()
