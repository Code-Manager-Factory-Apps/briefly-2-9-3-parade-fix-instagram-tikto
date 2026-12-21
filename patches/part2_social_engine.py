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

    replace('social core filter',
        "function candidateAllowed(candidate,kind,subject){const domain=hostOf(candidate.url),text=normalize([candidate.title,candidate.snippet,candidate.url].join(' '));return domain&&medium[kind]?.test(text)&&subjectEvidence(normalize(candidate.title),subject,kind)&&!rejected.test(text)&&!social.some(d=>inDomain(domain,d));}",
        "function candidateAllowed(candidate,kind,subject){const domain=hostOf(candidate.url),text=normalize([candidate.title,candidate.snippet,candidate.url].join(' '));if(kind==='social')return Boolean(parseSocialPostUrl(candidate.url,/instagram\\.com/i.test(candidate.url)?'Instagram':'TikTok')&&candidate.preview&&subjectEvidence(normalize(stripHashtags(candidate.title)),subject,'social')&&!/\\b(?:login|log in|sign in|sponsored|advertisement)\\b/i.test(text));return domain&&medium[kind]?.test(text)&&subjectEvidence(normalize(candidate.title),subject,kind)&&!rejected.test(text)&&!social.some(d=>inDomain(domain,d));}")

    replace('social engine short circuit',
        "let index=0;const verified=[];const worker=async()=>{while(index<candidates.length&&Date.now()<deadline){",
        "if(kind==='social'){const results=candidates.filter(hit=>hit.preview&&parseSocialPostUrl(hit.url,/instagram\\.com/i.test(hit.url)?'Instagram':'TikTok')).slice(0,limit).map(hit=>({url:hit.url,domain:hostOf(hit.url),title:hit.title,pageTitle:hit.title,snippet:hit.snippet||'',preview:hit.preview,original:hit.preview,width:hit.width||0,height:hit.height||0,paid:false,licenceGuess:'',textOnly:false,engine:hit.engine,score:0}));return {results,engineStatus,inspected:0,matched:results.length};}let index=0;const verified=[];const worker=async()=>{while(index<candidates.length&&Date.now()<deadline){")

    # Add a narrowly scoped exception to the logo engine's social host deny list.
    replace('logo social host gate',
        "const restricted=linkOnlyDomains.some(d=>within(domain,d));if(restricted){found.push({...row,domain,preview:'',original:'',paid:isPaid,textOnly:true,license:'',sourceConfirmed:false,score:5});return;}",
        "const restricted=linkOnlyDomains.some(d=>within(domain,d))&&!(kind==='social'&&parseSocialPostUrl(row.url,/instagram\\.com/i.test(row.url)?'Instagram':'TikTok'));if(restricted){found.push({...row,domain,preview:'',original:'',paid:isPaid,textOnly:true,license:'',sourceConfirmed:false,score:5});return;}")

    replace('social query validation',
        "query=String(query).trim().slice(0,160);subject=String(subject).trim().slice(0,100);if(/\\bsite\\s*:/i.test(query))throw Error('Use a plain keyword query.');const key=wholeWebKey(query,kind,subject);",
        "query=String(query).trim().slice(0,160);subject=String(subject).trim().slice(0,100);if(kind==='social'){if(!/^site:(?:instagram|tiktok)\\.com\\s+.+$/i.test(query))throw Error('Invalid social site query.');}else if(/\\bsite\\s*:/i.test(query))throw Error('Use a plain keyword query.');const key=wholeWebKey(query,kind,subject);")

    replace('hosted social relay fallback',
        "const response=await fetch('/api/web-search',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),signal:controller.signal});if(!response.ok)throw Error('Whole-web relay HTTP '+response.status);result=await response.json();",
        "try{const response=await fetch('/api/web-search',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),signal:controller.signal});if(!response.ok)throw Error('Whole-web relay HTTP '+response.status);result=await response.json();wholeWebRelayState='connected';}catch(error){if(kind!=='social')throw error;const fallback=await fetch('/.netlify/functions/logo-search',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({query,subject,kind:'social',page:1,limit:40,connected:false,key:''}),signal:controller.signal});if(!fallback.ok)throw Error('Social search relay unavailable');result=await fallback.json();wholeWebRelayState='connected';}")

    replace('social vision bypass',
        "function visionMode(image,brief){const classes=visionClasses(brief);",
        "function visionMode(image,brief){if(image?.socialReference)return '';const classes=visionClasses(brief);")

    replace('social load collector',
        "const tasks=[...(freeOnlineAvailable()||item.designSearch?[collectReferenceWeb(item,controller,publish,1,'free'),",
        "const tasks=[collectSocialReferences(item,controller,publish),...(freeOnlineAvailable()||item.designSearch?[collectReferenceWeb(item,controller,publish,1,'free'),")

    replace('social more collector',
        "try{const tasks=[];if(freeOnlineAvailable()||item.designSearch)tasks.push(collectReferenceWeb(item,controller,list=>publish(list,tracks[0]),",
        "try{const tasks=[collectSocialReferences(item,controller,list=>publish(list,tracks[0]))];if(freeOnlineAvailable()||item.designSearch)tasks.push(collectReferenceWeb(item,controller,list=>publish(list,tracks[0]),")

    replace('social retry route',
        "if(name==='Whole web images')await collectReferenceWeb(item,controller,publish,(item.referenceWebPage||1)+1,'free');else if(name==='Openverse')",
        "if(name==='Instagram'||name==='TikTok')await collectSocialSource(item,name,controller,publish);else if(name==='Whole web images')await collectReferenceWeb(item,controller,publish,(item.referenceWebPage||1)+1,'free');else if(name==='Openverse')")

    replace('social source retry eligibility',
        "function sourceCanRetry(name,item){return name==='Whole web images'||",
        "function sourceCanRetry(name,item){return name==='Instagram'||name==='TikTok'||name==='Whole web images'||")

    # This insertion sits before the stable whole-web normalizer and keeps helpers in
    # the main script's shared scope, available to the source/UI slice.
    anchor = "function wholeWebKey(query,kind,subject){"
    assert html.count(anchor) == 1, f'social helpers: expected one anchor, found {html.count(anchor)}'
    helpers = r'''function parseSocialPostUrl(value,platform){try{const u=new URL(String(value||''));if(!/^https?:$/.test(u.protocol)||u.username||u.password||u.port)return null;const host=u.hostname.toLowerCase().replace(/^www\./,'');let match,handle;if(platform==='Instagram'){if(host!=='instagram.com')return null;match=u.pathname.match(/^\/(?:([A-Za-z0-9._]{1,30})\/)?(p|reel|tv)\/([A-Za-z0-9_-]+)\/?$/i);if(!match)return null;handle=match[1]?'@'+match[1]:'@instagram';}else if(platform==='TikTok'){if(host!=='tiktok.com')return null;match=u.pathname.match(/^\/@([A-Za-z0-9._]{2,24})\/video\/(\d+)\/?$/i);if(!match)return null;handle='@'+match[1];}else return null;u.search='';u.hash='';return {platform,url:u.href,handle};}catch{return null;}}
function stripHashtags(value){return String(value||'').replace(/#[\p{L}\p{N}_]+/gu,' ').replace(/\s+/g,' ').trim();}
function cleanSocialCaption(raw){const text=String(raw||'').replace(/<[^>]*>/g,' ').replace(/&amp;/gi,'&').replace(/&quot;/gi,'"').replace(/&#39;|&apos;/gi,"'").replace(/&#\d+;/g,' ').replace(/#[\p{L}\p{N}_]+/gu,' ').replace(/[\p{Cc}\p{Cf}]+/gu,' ').replace(/\s+/g,' ').trim();return Array.from(text).slice(0,110).join('').trim();}
function socialSourcesAvailable(){if(typeof desktopBridge!=='undefined'&&desktopBridge)return true;try{return typeof window!=='undefined'&&/^https?:$/.test(window.location.protocol)&&navigator.onLine!==false;}catch{return false;}}
let wholeWebRelayState='unknown';
function socialBriefQueries(brief){const entries=briefQueries(brief).slice(0,3).map(x=>({query:x.query,part:x.part}));if(brief?.event){const country=brief.event.country||'',name=brief.event.name||'';for(const [query,part] of [[`${country} ${name} celebration`,'Event celebration'],[`${country} parade`,'Event parade'],[`${country} ${name} fireworks`,'Event fireworks']]){const normalized=query.replace(/\s+/g,' ').trim().toLowerCase();if(query.trim()&&!entries.some(x=>x.query.toLowerCase()===normalized))entries.push({query:query.replace(/\s+/g,' ').trim(),part});}}return entries.slice(0,6);}
async function collectSocialSource(item,platform,controller,publish){const key=platform==='Instagram'?'instagram.com':'tiktok.com',brief=item.brief||parseDesignBrief(item.keyword),available=socialSourcesAvailable();if(!available){item.sourceStates=item.sourceStates||{};item.sourceStates[platform]={pending:0,success:0,failed:0,retryAt:0,notConnected:true};wholeWebRelayState='unavailable';return [];}const queries=socialBriefQueries(brief),found=[],source=platform;item.sourceStates=item.sourceStates||{};item.sourceStates[platform]={pending:queries.length,success:0,failed:0,retryAt:0};let failures=0;for(const track of queries){if(controller?.signal?.aborted)break;const query=`site:${key} ${track.query}`;try{const reply=await queryWholeWeb(query,'social',brief.event?.country||brief.subjectCore,controller);wholeWebRelayState='connected';for(const hit of reply.results||[]){const parsed=parseSocialPostUrl(hit.url,platform);if(!parsed)continue;const title=cleanSocialCaption(hit.title||hit.pageTitle||hit.snippet);if(!title)continue;const gate={title:stripHashtags(title),description:'',source:platform,link:parsed.url};if(!isBriefRelevant(gate,brief))continue;const image={title,author:parsed.handle,creator:parsed.handle,source:platform,provider:platform,link:parsed.url,preview:hit.preview,full:hit.preview,description:'',license:'',access:'Freemium',previewOnly:true,socialReference:true,referenceOnly:true,referencePart:track.part,searchQuery:track.query,engines:hit.engines||[hit.engine].filter(Boolean)};found.push(image);}item.sourceStates[platform].success++;}catch{failures++;item.sourceStates[platform].failed++;if(!socialSourcesAvailable())break;}finally{item.sourceStates[platform].pending=Math.max(0,item.sourceStates[platform].pending-1);}}if(failures===queries.length){wholeWebRelayState='unavailable';item.sourceStates[platform]={pending:0,success:0,failed:failures,retryAt:0,notConnected:true};}else delete item.sourceStates[platform].notConnected;const unique=[...new Map(found.map(image=>[canonicalImageKey(image),image])).values()];if(unique.length&&typeof publish==='function')publish(unique);return unique;}
async function collectSocialReferences(item,controller,publish){if(!socialSourcesAvailable()){item.sourceStates=item.sourceStates||{};for(const name of ['Instagram','TikTok'])item.sourceStates[name]={pending:0,success:0,failed:0,retryAt:0,notConnected:true};wholeWebRelayState='unavailable';return [];}const results=await Promise.all(['Instagram','TikTok'].map(platform=>collectSocialSource(item,platform,controller,publish)));return results.flat();}
'''
    html = html.replace(anchor, helpers + anchor, 1)
    counts['social helper insertion'] = 1
    return html, counts
