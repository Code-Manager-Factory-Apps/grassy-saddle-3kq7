from __future__ import annotations


def apply_social_engine(html: str) -> tuple[str, dict[str, int]]:
    """Install the social reference search path into Briefly's main inline script."""
    counts: dict[str, int] = {}

    def replace(name: str, old: str, new: str) -> None:
        nonlocal html
        count = html.count(old)
        assert count == 1, f'{name}: expected one anchor, found {count}'
        html = html.replace(old, new, 1)
        counts[name] = count

    # Preserve whether Bing Images had an actual title (vs falling back to snippet desc).
    replace(
        'bing own title marker',
        "const url=urlOf(item.purl),title=plain(item.t||item.desc||'');if(url&&title)results.push({url,title,snippet:plain(item.desc||''),preview:urlOf(item.murl),width:Number(item.ow)||0,height:Number(item.oh)||0,engine:'Bing images'});",
        "const url=urlOf(item.purl),ownTitle=plain(item.t||''),title=ownTitle||plain(item.desc||'');if(url&&title)results.push({url,title,hasOwnTitle:Boolean(ownTitle),snippet:plain(item.desc||''),preview:urlOf(item.murl),width:Number(item.ow)||0,height:Number(item.oh)||0,engine:'Bing images'});",
    )

    replace(
        'social core filter',
        "function candidateAllowed(candidate,kind,subject){const domain=hostOf(candidate.url),text=normalize([candidate.title,candidate.snippet,candidate.url].join(' '));return domain&&medium[kind]?.test(text)&&subjectEvidence(normalize(candidate.title),subject,kind)&&!rejected.test(text)&&!social.some(d=>inDomain(domain,d));}",
        "function candidateAllowed(candidate,kind,subject){const domain=hostOf(candidate.url),text=normalize([candidate.title,candidate.snippet,candidate.url].join(' '));if(kind==='social'){const socialTitle=socialPostTitle(candidate);return Boolean(parseSocialPostUrl(candidate.url,/instagram\\.com/i.test(candidate.url)?'Instagram':'TikTok')&&candidate.preview&&!isSocialAdOrLogin(candidate)&&socialTitle&&subjectEvidence(normalize(stripHashtags(socialTitle)),subject,'social'));}return domain&&medium[kind]?.test(text)&&subjectEvidence(normalize(candidate.title),subject,kind)&&!rejected.test(text)&&!social.some(d=>inDomain(domain,d));}",
    )

    replace(
        'social engine short circuit',
        "let index=0;const verified=[];const worker=async()=>{while(index<candidates.length&&Date.now()<deadline){",
        "if(kind==='social'){const results=candidates.filter(hit=>hit.preview&&!isSocialAdOrLogin(hit)&&socialPostTitle(hit)&&parseSocialPostUrl(hit.url,/instagram\\.com/i.test(hit.url)?'Instagram':'TikTok')).slice(0,limit).map(hit=>({url:hit.url,domain:hostOf(hit.url),title:hit.title,pageTitle:hit.title,hasOwnTitle:hit.hasOwnTitle!==false,snippet:hit.snippet||'',preview:hit.preview,original:hit.preview,width:hit.width||0,height:hit.height||0,paid:false,licenceGuess:'',textOnly:false,engine:hit.engine,score:0}));return {results,engineStatus,inspected:0,matched:results.length};}let index=0;const verified=[];const worker=async()=>{while(index<candidates.length&&Date.now()<deadline){",
    )

    # Add a narrowly scoped exception to the logo engine's social host deny list.
    replace(
        'logo social host gate',
        "const restricted=linkOnlyDomains.some(d=>within(domain,d));if(restricted){found.push({...row,domain,preview:'',original:'',paid:isPaid,textOnly:true,license:'',sourceConfirmed:false,score:5});return;}",
        "const restricted=linkOnlyDomains.some(d=>within(domain,d))&&!(kind==='social'&&parseSocialPostUrl(row.url,/instagram\\.com/i.test(row.url)?'Instagram':'TikTok'));if(restricted){found.push({...row,domain,preview:'',original:'',paid:isPaid,textOnly:true,license:'',sourceConfirmed:false,score:5});return;}",
    )

    replace(
        'social query validation',
        "query=String(query).trim().slice(0,160);subject=String(subject).trim().slice(0,100);if(/\\bsite\\s*:/i.test(query))throw Error('Use a plain keyword query.');const key=wholeWebKey(query,kind,subject);",
        "query=String(query).trim().slice(0,160);subject=String(subject).trim().slice(0,100);if(kind==='social'){if(!/^site:(?:instagram|tiktok)\\.com\\s+.+$/i.test(query))throw Error('Invalid social site query.');}else if(/\\bsite\\s*:/i.test(query))throw Error('Use a plain keyword query.');const key=wholeWebKey(query,kind,subject);",
    )

    # Hosted relay gating: serialize initial probe, never fall back to logo-search on 401/429/abort,
    # and stop immediately once unavailability is confirmed.
    replace(
        'hosted social relay fallback',
        "const response=await fetch('/api/web-search',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),signal:controller.signal});if(!response.ok)throw Error('Whole-web relay HTTP '+response.status);result=await response.json();",
        "result=await fetchHostedWholeWeb(payload,kind,controller);",
    )

    # Keep whole-web connection state synchronized when the reference-web relay succeeds or fails.
    replace(
        'reference web relay state sync',
        "const response=await fetch('/.netlify/functions/logo-search',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),signal:controller.signal});if(!response.ok)throw Error('Whole-web relay HTTP '+response.status);result=await response.json();if(result.kind!=='reference')throw Error('Update the hosted Briefly deployment for general web search.');",
        "if(wholeWebLogoApiUnavailable&&wholeWebRelayState==='unavailable')throw Object.assign(Error('Whole-web relay unavailable'),{relayUnavailable:true});const response=await fetch('/.netlify/functions/logo-search',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),signal:controller.signal});if([404,405,501].includes(response.status)){wholeWebLogoApiUnavailable=true;if(wholeWebSearchApiUnavailable)wholeWebRelayState='unavailable';throw Object.assign(Error('Whole-web relay HTTP '+response.status),{status:response.status,relayUnavailable:true});}if(!response.ok)throw Object.assign(Error('Whole-web relay HTTP '+response.status),{status:response.status});try{result=await response.json();}catch{wholeWebLogoApiUnavailable=true;if(wholeWebSearchApiUnavailable)wholeWebRelayState='unavailable';throw Object.assign(Error('Whole-web relay unavailable'),{relayUnavailable:true});}if(result.kind!=='reference')throw Error('Update the hosted Briefly deployment for general web search.');wholeWebRelayState='connected';",
    )

    # Reset relay unavailability if the user explicitly connects with a Briefly key.
    replace(
        'reset relay on connect',
        "platformConnection.code=code;byId('source-code').value='';",
        "platformConnection.code=code;wholeWebRelayState='unknown';wholeWebSearchApiUnavailable=false;wholeWebLogoApiUnavailable=false;wholeWebSocialEndpoint='';byId('source-code').value='';",
    )

    replace(
        'social vision bypass',
        "function visionMode(image,brief){const classes=visionClasses(brief);",
        "function visionMode(image,brief){if(image?.socialReference)return '';const classes=visionClasses(brief);",
    )

    replace(
        'social load collector',
        "const tasks=[...(freeOnlineAvailable()||item.designSearch?[collectReferenceWeb(item,controller,publish,1,'free'),",
        "const tasks=[...(freeOnlineAvailable()||item.designSearch?[collectSocialReferences(item,controller,publish),collectReferenceWeb(item,controller,publish,1,'free'),",
    )

    replace(
        'social more collector',
        "try{const tasks=[];if(freeOnlineAvailable()||item.designSearch)tasks.push(collectReferenceWeb(item,controller,list=>publish(list,tracks[0]),",
        "try{const tasks=[];if(freeOnlineAvailable()||item.designSearch)tasks.push(collectSocialReferences(item,controller,list=>publish(list,tracks[0])),collectReferenceWeb(item,controller,list=>publish(list,tracks[0]),",
    )

    replace(
        'social retry route',
        "if(name==='Whole web images')await collectReferenceWeb(item,controller,publish,(item.referenceWebPage||1)+1,'free');else if(name==='Openverse')",
        "if(name==='Instagram'||name==='TikTok')await collectSocialSource(item,name,controller,publish);else if(name==='Whole web images')await collectReferenceWeb(item,controller,publish,(item.referenceWebPage||1)+1,'free');else if(name==='Openverse')",
    )

    # This insertion sits before the stable whole-web normalizer and keeps helpers in
    # the main script's shared scope, available to the source/UI slice.
    anchor = "function wholeWebKey(query,kind,subject){"
    assert html.count(anchor) == 1, f'social helpers: expected one anchor, found {html.count(anchor)}'
    helpers = r'''const IG_RESERVED_PATHS=new Set(['explore','discover','accounts','stories','tags','tag','hashtag','hashtags','login','signup','direct','reels','p','reel','tv','about','legal','api','graphql','oauth','challenge','directory','locations','web','ads','sponsored','popular','search','channel','channels','privacy','terms','help','press','developers','developer','static','session','nametag']);
function parseSocialPostUrl(value,platform){try{const u=new URL(String(value||''));if(!/^https?:$/.test(u.protocol)||u.username||u.password||u.port)return null;const host=u.hostname.toLowerCase().replace(/^(?:www\.|m\.)/,'');let match,handle='';if(platform==='Instagram'){if(host!=='instagram.com')return null;match=u.pathname.match(/^\/(p|reel|tv)\/([A-Za-z0-9_-]+)\/?$/i);if(!match){match=u.pathname.match(/^\/([A-Za-z0-9](?:[A-Za-z0-9._]{0,28}[A-Za-z0-9])?)\/(p|reel)\/([A-Za-z0-9_-]+)\/?$/i);if(!match||match[1].includes('..')||IG_RESERVED_PATHS.has(match[1].toLowerCase()))return null;handle='@'+match[1];}}else if(platform==='TikTok'){if(host!=='tiktok.com')return null;match=u.pathname.match(/^\/@([A-Za-z0-9._]{2,24})\/video\/(\d+)\/?$/i);if(!match)return null;handle='@'+match[1];}else return null;u.search='';u.hash='';return {platform,url:u.href,handle};}catch{return null;}}
function stripHashtags(value){return String(value||'').replace(/#[\p{L}\p{N}_]+/gu,' ').replace(/\s+/g,' ').trim();}
function cleanSocialCaption(raw){const text=String(raw||'').replace(/<[^>]*>/g,' ').replace(/&amp;/gi,'&').replace(/&quot;/gi,'"').replace(/&#39;|&apos;/gi,"'").replace(/&#\d+;/g,' ').replace(/#[\p{L}\p{N}_]+/gu,' ').replace(/[\p{Cc}\p{Cf}]+/gu,' ').replace(/\s+/g,' ').trim();return Array.from(text).slice(0,110).join('').trim();}
function isSocialAdOrLogin(hit,url=''){if(!hit)return true;if(hit.paid||hit.sponsored||hit.isAd||hit.ad||hit.promoted||hit.isSponsored)return true;const rawUrl=String(hit.url||hit.link||url||'');if(/[?&](?:ad_id|adgroup|utm_medium=paid|sponsored=1)\b/i.test(rawUrl))return true;const combined=[hit.title,hit.pageTitle,hit.snippet,hit.description,rawUrl].filter(Boolean).join(' ');if(/\b(?:login|log in|sign in|sign up|create account|sponsored|advertisement|promoted post|paid partnership)\b/i.test(combined))return true;if(/(?:^|[\s,;(])#(?:ad|ads|sponsored|promo|promoted|paidpartnership|advertisement)\b/i.test(combined))return true;return false;}
function socialPostTitle(hit){if(hit&&hit.hasOwnTitle===false)return '';const raw=String(hit?.title||hit?.pageTitle||'').trim();if(!raw)return '';return cleanSocialCaption(raw);}
let wholeWebRelayState='unknown';
let wholeWebSearchApiUnavailable=false;
let wholeWebLogoApiUnavailable=false;
let wholeWebSocialEndpoint='';
let wholeWebRelayProbe=null;
function socialSourcesAvailable(){if(typeof desktopBridge!=='undefined'&&desktopBridge)return true;if(wholeWebRelayState==='unavailable')return false;try{if(typeof window==='undefined'||!/^https?:$/.test(window.location.protocol)||navigator.onLine===false)return false;if(typeof freeOnlineAvailable==='function'&&!freeOnlineAvailable()&&!(typeof hasConnectedSources==='function'&&hasConnectedSources()))return false;return true;}catch{return false;}}
async function fetchHostedWholeWeb(payload,kind,controller){
  if(wholeWebRelayState==='unavailable')throw Object.assign(Error('Whole-web relay unavailable'),{relayUnavailable:true});
  if(wholeWebRelayProbe){await wholeWebRelayProbe.catch(()=>{});if(wholeWebRelayState==='unavailable')throw Object.assign(Error('Whole-web relay unavailable'),{relayUnavailable:true});}
  const run=async()=>{
    const parseJsonOrMissing=async(res,label)=>{const ct=String(res.headers?.get?.('content-type')||'');if(ct&&!/json/i.test(ct))throw Object.assign(Error(label+' non-JSON response'),{missingEndpoint:true});try{const data=await res.json();if(!data||!Array.isArray(data.results))throw Object.assign(Error(label+' invalid payload'),{missingEndpoint:true});return data;}catch(err){if(err?.missingEndpoint)throw err;throw Object.assign(Error(label+' invalid JSON'),{missingEndpoint:true});}};
    const tryWebSearch=async()=>{const response=await fetch('/api/web-search',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),signal:controller.signal});if(response.status===401||response.status===429){const retryAfter=Number(response.headers?.get?.('Retry-After'))||0;if(response.status===401)wholeWebRelayState='unavailable';throw Object.assign(Error('Whole-web relay HTTP '+response.status),{status:response.status,retryAfter,noFallback:true,relayUnavailable:response.status===401});}if([404,405,501].includes(response.status)){wholeWebSearchApiUnavailable=true;throw Object.assign(Error('Whole-web relay HTTP '+response.status),{status:response.status,missingEndpoint:true});}if(!response.ok)throw Object.assign(Error('Whole-web relay HTTP '+response.status),{status:response.status,noFallback:true});const data=await parseJsonOrMissing(response,'Whole-web relay');wholeWebRelayState='connected';if(kind==='social')wholeWebSocialEndpoint='web';return data;};
    const tryLogoFallback=async()=>{if(wholeWebLogoApiUnavailable){wholeWebRelayState='unavailable';throw Object.assign(Error('Social search relay unavailable'),{relayUnavailable:true});}const fallback=await fetch('/.netlify/functions/logo-search',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({query:payload.query,subject:payload.subject,kind:'social',page:1,limit:40,connected:false,key:''}),signal:controller.signal});if(fallback.status===401||fallback.status===429){const retryAfter=Number(fallback.headers?.get?.('Retry-After'))||0;if(fallback.status===401)wholeWebRelayState='unavailable';throw Object.assign(Error('Social relay HTTP '+fallback.status),{status:fallback.status,retryAfter,relayUnavailable:fallback.status===401});}if([404,405,501].includes(fallback.status)){wholeWebLogoApiUnavailable=true;wholeWebRelayState='unavailable';throw Object.assign(Error('Social search relay unavailable'),{status:fallback.status,relayUnavailable:true});}if(!fallback.ok)throw Object.assign(Error('Social relay HTTP '+fallback.status),{status:fallback.status});const data=await parseJsonOrMissing(fallback,'Social relay');wholeWebRelayState='connected';wholeWebSocialEndpoint='logo';return data;};
    if(kind==='social'&&wholeWebSocialEndpoint==='logo')return tryLogoFallback();
    if(kind==='social'&&wholeWebSearchApiUnavailable)return tryLogoFallback();
    try{return await tryWebSearch();}catch(error){if(error?.name==='AbortError'||controller?.signal?.aborted||error?.noFallback)throw error;if(error?.missingEndpoint||error instanceof TypeError){wholeWebSearchApiUnavailable=true;if(kind!=='social'){if(wholeWebLogoApiUnavailable)wholeWebRelayState='unavailable';throw Object.assign(error,{relayUnavailable:true});}try{return await tryLogoFallback();}catch(fbErr){if(fbErr?.missingEndpoint||fbErr instanceof TypeError){wholeWebLogoApiUnavailable=true;wholeWebRelayState='unavailable';throw Object.assign(Error('Social search relay unavailable'),{relayUnavailable:true});}throw fbErr;}}throw error;}
  };
  if(wholeWebRelayState==='unknown'){const probe=run();wholeWebRelayProbe=probe;try{return await probe;}finally{if(wholeWebRelayProbe===probe)wholeWebRelayProbe=null;}}
  return run();
}
function socialBriefQueries(brief,platform=''){const base=briefQueries(brief).slice(0,3).map(x=>({query:x.query,part:x.part}));if(brief?.event){const country=brief.event.country||'',name=brief.event.name||'';for(const [query,part] of [[`${country} ${name} celebration`,'Event celebration'],[`${country} parade`,'Event parade'],[`${country} ${name} fireworks`,'Event fireworks']]){const clean=query.replace(/\s+/g,' ').trim();const normalized=clean.toLowerCase();if(clean&&!base.some(x=>x.query.toLowerCase()===normalized))base.push({query:clean,part});}}const tracks=base.slice(0,6);const targets=platform==='Instagram'?[['Instagram','instagram.com']]:platform==='TikTok'?[['TikTok','tiktok.com']]:[['Instagram','instagram.com'],['TikTok','tiktok.com']];const out=[];for(const [name,host] of targets){for(const entry of tracks)out.push({platform:name,query:`site:${host} ${entry.query}`,rawQuery:entry.query,part:entry.part});}return out;}
async function collectSocialSource(item,platform,controller,publish){const brief=item.brief||parseDesignBrief(item.keyword),available=socialSourcesAvailable();item.sourceStates=item.sourceStates||{};if(!available){item.sourceStates[platform]={pending:0,success:0,failed:0,retryAt:0,notConnected:true};if(item.id!==undefined&&typeof byId==='function'&&byId('visuals-'+item.id))scheduleSourceRefresh(item);return [];}const queries=socialBriefQueries(brief,platform),found=[];item.sourceStates[platform]={pending:queries.length,success:0,failed:0,retryAt:0};let failures=0,relayUnavailable=false;for(const track of queries){if(controller?.signal?.aborted)break;if(!socialSourcesAvailable()){relayUnavailable=true;break;}try{const reply=await queryWholeWeb(track.query,'social',brief.event?.country||brief.subjectCore,controller);for(const hit of reply.results||[]){const parsed=parseSocialPostUrl(hit.url||hit.link,platform);if(!parsed)continue;if(isSocialAdOrLogin(hit,parsed.url))continue;const title=socialPostTitle(hit);if(!title)continue;if(!isBriefRelevant({title:stripHashtags(title),description:'',source:platform,link:parsed.url},brief))continue;const preview=safeWebUrl(hit.preview||hit.thumbnail||'');const image={title,author:parsed.handle,creator:parsed.handle,source:platform,provider:platform,link:parsed.url,preview,full:preview,description:'',license:'',access:'Freemium',previewOnly:true,socialReference:true,referenceOnly:true,referencePart:track.part,searchQuery:track.rawQuery,engines:hit.engines||[hit.engine].filter(Boolean)};found.push(image);}item.sourceStates[platform].success++;}catch(error){if(error?.name==='AbortError'||controller?.signal?.aborted)break;if(error?.relayUnavailable||wholeWebRelayState==='unavailable'){relayUnavailable=true;break;}failures++;item.sourceStates[platform].failed++;if(error?.status===429){item.sourceStates[platform].retryAt=Math.max(item.sourceStates[platform].retryAt||0,Date.now()+Math.min(300,error.retryAfter||60)*1000);break;}if(error?.status===401){relayUnavailable=true;break;}}finally{item.sourceStates[platform].pending=Math.max(0,item.sourceStates[platform].pending-1);}}item.sourceStates[platform].pending=0;if(relayUnavailable&&!item.sourceStates[platform].success){item.sourceStates[platform]={pending:0,success:0,failed:0,retryAt:0,notConnected:true};}else if(failures===queries.length&&wholeWebRelayState!=='connected'){wholeWebRelayState='unavailable';item.sourceStates[platform]={pending:0,success:0,failed:0,retryAt:0,notConnected:true};}else delete item.sourceStates[platform].notConnected;const unique=[...new Map(found.map(image=>[canonicalImageKey(image),image])).values()];if(unique.length&&typeof publish==='function')publish(unique);if(item.id!==undefined&&typeof byId==='function'&&byId('visuals-'+item.id))scheduleSourceRefresh(item);return unique;}
async function collectSocialReferences(item,controller,publish){if(!socialSourcesAvailable()){item.sourceStates=item.sourceStates||{};for(const name of ['Instagram','TikTok'])item.sourceStates[name]={pending:0,success:0,failed:0,retryAt:0,notConnected:true};if(item.id!==undefined&&typeof byId==='function'&&byId('visuals-'+item.id))scheduleSourceRefresh(item);return [];}const results=await Promise.all(['Instagram','TikTok'].map(platform=>collectSocialSource(item,platform,controller,publish)));return results.flat();}
'''
    html = html.replace(anchor, helpers + anchor, 1)
    counts['social helper insertion'] = 1
    return html, counts
