"""Slice 3: Instagram & TikTok UI, chips, preview fallback, and rights patch."""
from __future__ import annotations

import pathlib
import subprocess
import sys
import tempfile


def _replace_once(html: str, name: str, old: str, new: str, counts: dict[str, int]) -> str:
    count = html.count(old)
    assert count == 1, f"{name}: expected count==1, got {count}"
    counts[name] = count
    return html.replace(old, new, 1)


def apply_social_ui(html: str) -> tuple[str, dict[str, int]]:
    """Apply Instagram & TikTok UI, chips, preview proxy fallback, and rights guards."""
    counts: dict[str, int] = {}

    # U0: Self-contained non-base64 SVG icon & empty-dialog placeholder to prevent 404 and no-src broken img.
    inline_icon = (
        "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
        "%3Crect width='32' height='32' rx='8' fill='%23365a43'/%3E"
        "%3Ctext x='16' y='22' text-anchor='middle' fill='%23fff' font-size='18' font-family='sans-serif'%3EB%3C/text%3E%3C/svg%3E"
    )
    html = _replace_once(
        html,
        "U0_favicon",
        '<link rel="icon" href="icons/icon-192.png">',
        f'<link rel="icon" href="{inline_icon}">',
        counts,
    )
    html = _replace_once(
        html,
        "U0_apple_icon",
        '<link rel="apple-touch-icon" href="icons/icon-192.png">',
        f'<link rel="apple-touch-icon" href="{inline_icon}">',
        counts,
    )
    html = _replace_once(
        html,
        "U0_dialog_image",
        '<img class="dialog-image" id="dialog-image" alt="">',
        '<img class="dialog-image" id="dialog-image" alt="" src="data:image/svg+xml,%3Csvg xmlns=\'http://www.w3.org/2000/svg\' width=\'1\' height=\'1\'/%3E">',
        counts,
    )

    # U1: Never treat social references as free-licensed downloads.
    html = _replace_once(
        html,
        "U1_is_free_licensed",
        "function isFreeLicensed(image){const license=String(image.license||'').toLowerCase().trim();",
        "function isFreeLicensed(image){if(image?.socialReference)return false;const license=String(image.license||'').toLowerCase().trim();",
        counts,
    )

    # U2: Exact rights badge for socialReference cards.
    html = _replace_once(
        html,
        "U2_license_badge",
        "function licenseBadge(result){if(resourceAccess(result)==='Paid')return {text:'Paid license required',kind:'',note:'Public listing preview. Purchase the license on its original source.'};",
        "function licenseBadge(result){if(result.socialReference)return {text:'Reference only',kind:'',note:'Reference only · © the photographer — open the original post to credit or ask for use.'};if(resourceAccess(result)==='Paid')return {text:'Paid license required',kind:'',note:'Public listing preview. Purchase the license on its original source.'};",
        counts,
    )

    # U3: makeVisualTile — unified error+timeout hotlink->preview-proxy fallback with own timer,
    # neutral placeholder, new-tab click, handle only when known, exact rights footer, no-export guard.
    old_tile = (
        "  function makeVisualTile(result,tags=null) {\n"
        "    const card=element('article','visual-card');const frame=element('button','visual-frame');frame.type='button';frame.setAttribute('aria-label',`Enlarge ${result.title}`);\n"
        "    const placeholder=element('span','visual-placeholder','Loading preview…');const retry=element('button','plain','Retry preview');retry.type='button';retry.hidden=true;const previewKey=result.preview+'|'+(result.full||'');let attempts=previewFailureCache.get(previewKey)||0,timer=null,observer=null,activeImage=null,finished=false;\n"
        "    const stop=()=>{clearTimeout(timer);timer=null;observer?.disconnect();observer=null;};\n"
        "    const fail=image=>{if(activeImage!==image||finished)return;finished=true;stop();if(frame.isConnected===false)return;previewFailureCache.set(previewKey,attempts);frame.replaceChildren(element('span','image-unavailable',result.title+' · '+result.source+' — preview unavailable'));retry.hidden=attempts>=2;frame.disabled=true;};\n"
        "    const attempt=()=>{stop();attempts++;finished=false;frame.disabled=false;retry.hidden=true;const img=element('img','waiting');activeImage=img;img.alt=result.title;img.decoding='async';img.loading='lazy';img.referrerPolicy='no-referrer';placeholder.hidden=false;placeholder.textContent=attempts===1?'Loading preview…':'Retrying preview…';frame.replaceChildren(img,placeholder);\n"
        "      const startTimer=()=>{if(timer===null&&!finished)timer=setTimeout(()=>fail(img),8000);};\n"
        "      img.addEventListener('load',()=>{if(activeImage!==img||finished)return;finished=true;stop();previewFailureCache.delete(previewKey);img.className='';placeholder.hidden=true;retry.hidden=true;});img.addEventListener('error',()=>fail(img));\n"
        "      if(typeof IntersectionObserver==='function'){observer=new IntersectionObserver(entries=>{if(entries.some(entry=>entry.isIntersecting)){observer?.disconnect();observer=null;startTimer();}},{rootMargin:'100px'});observer.observe(frame);}else if(typeof window!=='undefined')startTimer();\n"
        "      img.src=attempts===1?result.preview:(result.full||result.preview);\n"
        "    };retry.addEventListener('click',()=>{if(attempts<2)attempt();});if(attempts){frame.replaceChildren(element('span','image-unavailable',result.title+' · '+result.source+' — preview unavailable'));retry.hidden=attempts>=2;frame.disabled=true;}else attempt();frame.addEventListener('click',()=>showImage(result));\n"
        "    const caption=element('div','visual-caption');const title=element('div','visual-title',result.title);title.title=result.title;\n"
        "    const source=result.offlineStudy?element('span','visual-source',result.source):external(result.link,'visual-source',result.source+(result.license?` · ${result.license}`:''));source.title=result.offlineStudy?'Original offline design exercise':'Open original source';source.style.display='block';\n"
        "    if(result.creator&&result.creatorLink){const credit=external(result.creatorLink,'visual-source',`Photo by ${result.creator}`);credit.style.display='block';caption.append(title,source,credit);}else caption.append(title,source);\n"
        "    const badge=licenseBadge(result);const badgeElement=element('span','license-badge'+(badge.kind?' '+badge.kind:''),badge.text);badgeElement.title=badge.note;const access=resourceAccess(result);caption.append(element('span','access-badge'+(access==='Paid'?' paid':''),access),badgeElement,retry);if(result.professionalPreview&&result.description)caption.append(element('p','table-note',result.description.slice(0,155)));if(result.visualVerification)caption.append(element('span','license-badge ok',result.visualVerification));if(result.referencePart)caption.append(element('div','reference-part',`Why matched · ${result.referencePart}${result.searchQuery?' · '+result.searchQuery:''}${result.dominantColor?' · '+result.dominantColor:''}`));\n"
        "    if(tags){const tagRow=element('div','image-tags');for(const tag of tags){const chip=element('span','image-tag');const dot=element('i');dot.style.background=tag.hex;chip.append(dot,element('span','',tag.label));tagRow.append(chip);}if(tags.length)caption.append(tagRow);}\n"
        "    const actions=element('div','visual-actions');const resolution=element('span','visual-source',result.width&&result.height?`${result.width} × ${result.height}`:'');actions.append(resolution);if(access==='Free')actions.append(external(result.link,'plain',result.previewOnly?'Get original on source ↗':'Original source ↗'));if(access==='Paid'){actions.append(external(result.link,'plain',result.collectionPreview?'Browse paid source ↗':'Buy on source ↗'),element('span','access-badge paid','Price on source'));}else if(access==='Freemium'){actions.append(external(result.link,'plain','Original source ↗'));}else if(!result.previewOnly){const exportButton=element('button','plain','Export');exportButton.type='button';exportButton.addEventListener('click',()=>showImage(result));actions.append(exportButton);}if(state.filter==='free'&&isFreeLicensed(result)&&!result.previewOnly){const save=element('button','plain','Save JPG');save.type='button';const status=element('p','table-note');save.addEventListener('click',()=>exportImage(result,'jpg',save,status));actions.append(save);caption.append(actions,status);}else caption.append(actions);card.append(frame,caption);return card;\n"
        "  }"
    )
    new_tile = (
        "  let socialPreviewProxyUnavailable=false;\n"
        "  async function fetchSocialPreviewUrl(url){if(typeof url!=='string'||!/^https?:/i.test(url))return '';const ac=new AbortController();const to=setTimeout(()=>ac.abort(),10000);try{let reply;if(desktopBridge)reply=await nativeRequest('preview-fetch',{url});else if(typeof window!=='undefined'&&/^https?:$/.test(window.location.protocol)&&!socialPreviewProxyUnavailable&&(typeof socialSourcesAvailable!=='function'||socialSourcesAvailable())){const res=await fetch('/.netlify/functions/image-preview?url='+encodeURIComponent(url),{signal:ac.signal});if([404,405,501].includes(res.status)){socialPreviewProxyUnavailable=true;return '';}if(!res.ok)return '';reply=await res.json();}const mime=String(reply?.contentType||'').split(';')[0].toLowerCase();if(!reply?.base64||!/^image\\/(?:jpeg|png|webp|gif|avif)$/.test(mime)||![200,206].includes(reply.status))return '';return 'data:'+mime+';base64,'+reply.base64;}catch{return '';}finally{clearTimeout(to);}}\n"
        "  function makeVisualTile(result,tags=null) {\n"
        "    const isSocial=Boolean(result.socialReference);\n"
        "    const card=element('article','visual-card');const frame=element('button','visual-frame');frame.type='button';frame.setAttribute('aria-label',isSocial?`Open original post: ${result.title}`:`Enlarge ${result.title}`);\n"
        "    const placeholder=element('span','visual-placeholder','Loading preview…');const retry=element('button','plain','Retry preview');retry.type='button';retry.hidden=true;const previewKey=result.preview+'|'+(result.full||'');let attempts=previewFailureCache.get(previewKey)||0,timer=null,observer=null,activeImage=null,finished=false;\n"
        "    const stop=()=>{clearTimeout(timer);timer=null;observer?.disconnect();observer=null;};\n"
        "    const fail=image=>{if(activeImage!==image||finished)return;finished=true;stop();if(frame.isConnected===false)return;previewFailureCache.set(previewKey,attempts);frame.replaceChildren(element('span','image-unavailable',result.title+' · '+result.source+' — preview unavailable'));retry.hidden=attempts>=2;frame.disabled=!isSocial;};\n"
        "    const attempt=()=>{stop();attempts++;finished=false;frame.disabled=false;retry.hidden=true;if(isSocial&&!result.preview){finished=true;frame.replaceChildren(element('span','image-unavailable',result.title+' · '+result.source+' — preview unavailable'));return;}let proxyTried=false,proxyInFlight=false;const img=element('img','waiting');activeImage=img;img.alt=result.title;img.decoding='async';img.loading='lazy';img.referrerPolicy='no-referrer';placeholder.hidden=false;placeholder.textContent=attempts===1?'Loading preview…':'Retrying preview…';frame.replaceChildren(img,placeholder);\n"
        "      const recoverOrFail=async()=>{if(activeImage!==img||finished||proxyInFlight)return;clearTimeout(timer);timer=null;if(isSocial&&!proxyTried){proxyTried=true;proxyInFlight=true;placeholder.textContent='Loading preview…';const sourceUrl=result.preview||img.getAttribute('src')||'';const proxied=await fetchSocialPreviewUrl(sourceUrl);proxyInFlight=false;if(activeImage!==img||finished)return;if(proxied){timer=setTimeout(()=>fail(img),10000);img.src=proxied;return;}}fail(img);};\n"
        "      const startTimer=()=>{if(timer===null&&!finished&&!proxyInFlight)timer=setTimeout(()=>recoverOrFail(),8000);};\n"
        "      img.addEventListener('load',()=>{if(activeImage!==img||finished)return;finished=true;stop();previewFailureCache.delete(previewKey);img.className='';placeholder.hidden=true;retry.hidden=true;});\n"
        "      img.addEventListener('error',()=>recoverOrFail());\n"
        "      if(typeof IntersectionObserver==='function'){observer=new IntersectionObserver(entries=>{if(entries.some(entry=>entry.isIntersecting)){observer?.disconnect();observer=null;startTimer();}},{rootMargin:'100px'});observer.observe(frame);}else if(typeof window!=='undefined')startTimer();\n"
        "      img.src=attempts===1?result.preview:(result.full||result.preview);\n"
        "    };retry.addEventListener('click',()=>{if(attempts<2)attempt();});if(attempts){frame.replaceChildren(element('span','image-unavailable',result.title+' · '+result.source+' — preview unavailable'));retry.hidden=attempts>=2;frame.disabled=!isSocial;}else attempt();frame.addEventListener('click',()=>{if(isSocial&&result.link){window.open(result.link,'_blank','noopener,noreferrer');return;}showImage(result);});\n"
        "    const caption=element('div','visual-caption');const title=element('div','visual-title',result.title);title.title=result.title;\n"
        "    const socialHandle=isSocial?(result.author||result.creator||''):'';\n"
        "    const source=result.offlineStudy?element('span','visual-source',result.source):external(result.link,'visual-source',result.source+(isSocial?(socialHandle?` · ${socialHandle}`:''):result.license?` · ${result.license}`:''));source.title=result.offlineStudy?'Original offline design exercise':'Open original source';source.style.display='block';\n"
        "    if(!isSocial&&result.creator&&result.creatorLink){const credit=external(result.creatorLink,'visual-source',`Photo by ${result.creator}`);credit.style.display='block';caption.append(title,source,credit);}else caption.append(title,source);\n"
        "    const badge=licenseBadge(result);const badgeElement=element('span','license-badge'+(badge.kind?' '+badge.kind:''),badge.text);badgeElement.title=badge.note;const access=resourceAccess(result);caption.append(element('span','access-badge'+(access==='Paid'?' paid':''),access),badgeElement,retry);if(isSocial)caption.append(element('p','table-note','Reference only · © the photographer — open the original post to credit or ask for use.'));if(result.professionalPreview&&result.description)caption.append(element('p','table-note',result.description.slice(0,155)));if(result.visualVerification)caption.append(element('span','license-badge ok',result.visualVerification));if(result.referencePart)caption.append(element('div','reference-part',`Why matched · ${result.referencePart}${result.searchQuery?' · '+result.searchQuery:''}${result.dominantColor?' · '+result.dominantColor:''}`));\n"
        "    if(tags){const tagRow=element('div','image-tags');for(const tag of tags){const chip=element('span','image-tag');const dot=element('i');dot.style.background=tag.hex;chip.append(dot,element('span','',tag.label));tagRow.append(chip);}if(tags.length)caption.append(tagRow);}\n"
        "    const actions=element('div','visual-actions');const resolution=element('span','visual-source',result.width&&result.height?`${result.width} × ${result.height}`:'');actions.append(resolution);if(access==='Free'&&!isSocial)actions.append(external(result.link,'plain',result.previewOnly?'Get original on source ↗':'Original source ↗'));if(access==='Paid'&&!isSocial){actions.append(external(result.link,'plain',result.collectionPreview?'Browse paid source ↗':'Buy on source ↗'),element('span','access-badge paid','Price on source'));}else if(access==='Freemium'||isSocial){actions.append(external(result.link,'plain',isSocial?'Original post ↗':'Original source ↗'));}else if(!result.previewOnly){const exportButton=element('button','plain','Export');exportButton.type='button';exportButton.addEventListener('click',()=>showImage(result));actions.append(exportButton);}if(state.filter==='free'&&isFreeLicensed(result)&&!result.previewOnly&&!isSocial){const save=element('button','plain','Save JPG');save.type='button';const status=element('p','table-note');save.addEventListener('click',()=>exportImage(result,'jpg',save,status));actions.append(save);caption.append(actions,status);}else caption.append(actions);card.append(frame,caption);return card;\n"
        "  }"
    )
    html = _replace_once(html, "U3_make_visual_tile", old_tile, new_tile, counts)

    # U4: Guard prepareImageExport against socialReference.
    html = _replace_once(
        html,
        "U4_prepare_image_export",
        "async function prepareImageExport(result,format,status){if(result.previewOnly)throw Error('Download the original file from its source website.');",
        "async function prepareImageExport(result,format,status){if(result.previewOnly||result.socialReference)throw Error('Download the original file from its source website.');",
        counts,
    )

    # U5: Exclude socialReference from downloadFreeImages.
    html = _replace_once(
        html,
        "U5_download_free_images",
        "const images=(item.freeImages||item.images.filter(isFreeLicensed)).filter(image=>!image.previewOnly).slice(0,10)",
        "const images=(item.freeImages||item.images.filter(isFreeLicensed)).filter(image=>!image.previewOnly&&!image.socialReference&&!isSocialReference(image)).slice(0,10)",
        counts,
    )

    # U6: Neutral not-connected state and partial-result filter label in sourceChipText.
    html = _replace_once(
        html,
        "U6_source_chip_text",
        "  function sourceChipText(name,amount,source,now=Date.now()){\n    const count=amount?' ('+amount+')':'';const retryAt=source?.retryAt||0;\n    if(retryAt>now)",
        "  function sourceChipText(name,amount,source,now=Date.now()){\n    if(source?.notConnected&&!amount)return name+' — not connected';\n    const count=amount?' ('+amount+')':'';const retryAt=source?.retryAt||0;\n    if(amount){if(source?.pending)return name+count+' — searching…';if(source?.failed)return name+count+' · partial';return name+count;}\n    if(retryAt>now)",
        counts,
    )

    # U7: Include Instagram and TikTok in sourceCanRetry (single authoritative registration).
    html = _replace_once(
        html,
        "U7_source_can_retry",
        "function sourceCanRetry(name,item){return name==='Whole web images'||name==='iNaturalist'",
        "function sourceCanRetry(name,item){return name==='Whole web images'||name==='Instagram'||name==='TikTok'||name==='iNaturalist'",
        counts,
    )

    # U8: Register Instagram & TikTok chips adjacent to Whole web images, with exact tooltip,
    # not-connected state, and separated filter vs retry controls on partial failures.
    old_chips = (
        "    const counts=new Map();for(const image of scoped){const name=imageSourceName(image);counts.set(name,(counts.get(name)||0)+1);}const statuses=item.sourceStates||{};const known=new Set([...counts.keys(),...Object.keys(statuses)]);if(freeOnlineAvailable()||item.designSearch){known.add('Openverse');known.add('Wikimedia Commons');for(const site of [...publicationsFor(item),...resourceSitesFor(item)])known.add(site.name);}\n"
        "    const tier=name=>name==='Wikimedia Commons'?3:name==='Openverse'?1:pressNames.has(name.toLowerCase())||publicationsFor(item).some(site=>site.name===name)?0:2;const row=element('div','angle-list'),quiet=[];for(const name of [...known].sort((a,b)=>tier(a)-tier(b)||a.localeCompare(b))){const amount=counts.get(name)||0;const source=statuses[name];const button=element('button','',sourceChipText(name,amount,source));button.type='button';button.dataset.sourceName=name;button.dataset.sourceCount=amount;button.dataset.keywordId=item.id;\n"
        "      const update=()=>{const current=item.sourceStates?.[name];button.textContent=sourceChipText(name,amount,current);button.disabled=Boolean(current?.pending||current?.retryAt>Date.now()||!amount&&!(current?.failed&&sourceCanRetry(name,item)));button.setAttribute('aria-pressed',String(item.imageSource===name));};update();\n"
        "      button.addEventListener('click',()=>{const source=item.sourceStates?.[name];if(source?.failed&&sourceCanRetry(name,item)&&!(source.retryAt>Date.now())&&!source.pending){retryVisualSource(item,name);return;}if(amount){item.imageSource=item.imageSource===name?'':name;item.visibleCount=visualBatch();refreshVisualPanels(item);}});if(!amount&&!statuses[name]?.pending)quiet.push(button);else row.append(button);"
    )
    new_chips = (
        "    const counts=new Map();for(const image of scoped){const name=imageSourceName(image);counts.set(name,(counts.get(name)||0)+1);}item.sourceStates=item.sourceStates||{};const statuses=item.sourceStates;const socialOk=typeof socialSourcesAvailable==='function'?socialSourcesAvailable():freeOnlineAvailable();for(const socialName of ['Instagram','TikTok']){if(!socialOk&&!counts.get(socialName)&&(!statuses[socialName]||(!statuses[socialName].success&&!statuses[socialName].pending)))statuses[socialName]={pending:0,success:0,failed:0,retryAt:0,notConnected:true};}const known=new Set([...counts.keys(),...Object.keys(statuses),'Instagram','TikTok']);if(freeOnlineAvailable()||item.designSearch){known.add('Whole web images');known.add('Openverse');known.add('Wikimedia Commons');for(const site of [...publicationsFor(item),...resourceSitesFor(item)])known.add(site.name);}\n"
        "    const webSocialOrder={'Whole web images':0,'Instagram':1,'TikTok':2};const tier=name=>name==='Wikimedia Commons'?4:name in webSocialOrder?2:name==='Openverse'?1:pressNames.has(name.toLowerCase())||publicationsFor(item).some(site=>site.name===name)?0:3;const row=element('div','angle-list'),quiet=[];for(const name of [...known].sort((a,b)=>tier(a)-tier(b)||(a in webSocialOrder&&b in webSocialOrder?webSocialOrder[a]-webSocialOrder[b]:a.localeCompare(b)))){const amount=counts.get(name)||0;const source=statuses[name];const button=element('button','',sourceChipText(name,amount,source));button.type='button';button.dataset.sourceName=name;button.dataset.sourceCount=amount;button.dataset.keywordId=item.id;if(name==='Instagram'||name==='TikTok')button.title='Research reference. Photographers keep all rights.';\n"
        "      let retryBtn=null;if(amount&&source?.failed&&sourceCanRetry(name,item)&&!source.notConnected){retryBtn=element('button','plain','Retry');retryBtn.type='button';retryBtn.dataset.retrySource=name;retryBtn.setAttribute('aria-label',`Retry ${name}`);retryBtn.title=`Retry ${name}`;retryBtn.addEventListener('click',()=>{const current=item.sourceStates?.[name];if(!current?.pending&&!(current?.retryAt>Date.now()))retryVisualSource(item,name);});}\n"
        "      const update=()=>{const current=item.sourceStates?.[name];const now=Date.now();button.textContent=sourceChipText(name,amount,current,now);button.disabled=amount?false:Boolean(current?.notConnected||current?.pending||current?.retryAt>now||!(current?.failed&&sourceCanRetry(name,item)));button.setAttribute('aria-pressed',String(item.imageSource===name));if(retryBtn){const wait=current?.retryAt>now?Math.ceil((current.retryAt-now)/1000):0;retryBtn.textContent=current?.pending?'Retrying…':wait?`Retry in ${wait}s`:'Retry';retryBtn.disabled=Boolean(current?.pending||wait>0);}};update();\n"
        "      button.addEventListener('click',()=>{const current=item.sourceStates?.[name];if(amount){item.imageSource=item.imageSource===name?'':name;item.visibleCount=visualBatch();refreshVisualPanels(item);return;}if(current?.notConnected)return;if(current?.failed&&sourceCanRetry(name,item)&&!(current.retryAt>Date.now())&&!current.pending)retryVisualSource(item,name);});if(!amount&&!statuses[name]?.pending&&!statuses[name]?.notConnected)quiet.push(button);else{row.append(button);if(retryBtn)row.append(retryBtn);}"
    )
    html = _replace_once(html, "U8_append_source_chips", old_chips, new_chips, counts)

    # U9: Empty-tab notice for Social references tab (consistent with whole-web relay state & chips).
    html = _replace_once(
        html,
        "U9_social_empty_notice",
        "if(scopedView&&!scoped.length&&item.images.length)panel.append(element('p','table-note',state.filter==='social'?'No publicly indexed Instagram or TikTok image matches have returned yet. Connect web search for direct previews.':'No matching images with verified free-use license metadata have returned yet.'));",
        "if(scopedView&&!scoped.length&&(item.images.length||state.filter==='social')){const socialOff=(typeof socialSourcesAvailable==='function'&&!socialSourcesAvailable())||Boolean(item.sourceStates?.Instagram?.notConnected&&item.sourceStates?.TikTok?.notConnected);panel.append(element('p','table-note',state.filter==='social'?(socialOff?'Instagram and TikTok — not connected. Connect web search for direct previews.':'No publicly indexed Instagram or TikTok image matches have returned yet. Connect web search for direct previews.'):'No matching images with verified free-use license metadata have returned yet.'));}",
        counts,
    )

    # U10: Exclude socialReference from makeMoodItems (no catalog/mood re-hosting).
    html = _replace_once(
        html,
        "U10_make_mood_items",
        "for(const image of item.images.filter(image=>!isSyntheticStudy(image)&&resourceAccess(image)!=='Paid').slice(0,6))",
        "for(const image of item.images.filter(image=>!isSyntheticStudy(image)&&!image.socialReference&&!isSocialReference(image)&&resourceAccess(image)!=='Paid').slice(0,6))",
        counts,
    )

    return html, counts


def _extract_main_script(html: str) -> str:
    start = html.find("<script>\n  'use strict';")
    assert start != -1, "Main inline <script> start not found"
    end = html.find("</script>", start)
    assert end != -1, "Main inline <script> end not found"
    return html[start + len("<script>") : end]


if __name__ == "__main__":
    default_input = (
        pathlib.Path(__file__).resolve().parents[2] / "inputs" / "app_shd6ruzly9.html"
    )
    in_path = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else default_input
    raw = in_path.read_text(encoding="utf-8")
    patched, counts = apply_social_ui(raw)
    assert all(v == 1 for v in counts.values()), f"Bad counts: {counts}"
    assert "Reference only · © the photographer — open the original post to credit or ask for use." in patched
    assert "Research reference. Photographers keep all rights." in patched

    js_text = _extract_main_script(patched)
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=True) as tf:
        tf.write(js_text)
        tf.flush()
        proc = subprocess.run(["node", "--check", tf.name], capture_output=True, text=True)
        if proc.returncode != 0:
            print(proc.stderr, file=sys.stderr)
            sys.exit(proc.returncode)

    print("apply_social_ui OK:", counts)
    print("bytes before:", len(raw.encode("utf-8")), "after:", len(patched.encode("utf-8")))
    print("node --check: PASS")
