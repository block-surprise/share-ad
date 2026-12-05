(function(){
"use strict";
var stage=document.getElementById("stage");
function el(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e;}
function isSafeImg(u){return typeof u==="string"&&/^https?:\/\//i.test(u);}
function decodeData(code){
  var b64=code.replace(/-/g,"+").replace(/_/g,"/");
  while(b64.length%4){b64+="=";}
  var bin=atob(b64),bytes=new Uint8Array(bin.length);
  for(var i=0;i<bin.length;i++){bytes[i]=bin.charCodeAt(i);}
  return JSON.parse(new TextDecoder().decode(bytes));
}
function flashButton(btn,text){var old=btn.textContent;btn.textContent=text;setTimeout(function(){btn.textContent=old;},1600);}
function copyText(text,btn){
  function done(){flashButton(btn,"コピーしました");}
  function fallback(){var ta=document.createElement("textarea");ta.value=text;ta.setAttribute("readonly","");ta.style.position="fixed";ta.style.opacity="0";document.body.appendChild(ta);ta.select();try{document.execCommand("copy");}catch(e){}document.body.removeChild(ta);done();}
  if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(text).then(done,fallback);}else{fallback();}
}

var data=null;
try{data=JSON.parse(document.getElementById("quiz-data").textContent);}catch(e){data=null;}
var WORKER_URL="https://share.proluce.workers.dev";
var playerName="",answers=[],submitted=false;
function submitResult(summary){
  if(submitted||!data.slug)return;submitted=true;
  try{
    fetch(WORKER_URL,{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({type:"quiz-result",slug:data.slug,result:{name:playerName||"",answers:answers,summary:summary,at:new Date().toISOString()}})})
      .catch(function(){});
  }catch(e){}
}

function valid(d){
  if(!d||typeof d!=="object")return false;
  if(["quiz","diag","compat","poll","card"].indexOf(d.mode)<0)return false;
  if(typeof d.title!=="string"||!d.title)return false;
  if(d.mode==="card")return typeof d.message==="string"&&!!d.message;
  if(!Array.isArray(d.questions)||!d.questions.length)return false;
  for(var i=0;i<d.questions.length;i++){
    var q=d.questions[i];
    if(!q||typeof q.q!=="string"||!Array.isArray(q.choices)||q.choices.length<2)return false;
  }
  if(d.mode==="diag"&&(!Array.isArray(d.results)||!d.results.length))return false;
  return true;
}

function showError(){
  stage.innerHTML="";
  stage.appendChild(el("h1",null,"クイズを読めませんでした"));
  stage.appendChild(el("p","lead","リンクが壊れているか、クイズのデータが入っていません。自分でクイズや診断を作って友達に送ることもできます。"));
  var a=el("a","btn wide","クイズ＆診断メーカーを開く");a.href="/quiz/";
  stage.appendChild(a);
}
if(!valid(data)){showError();return;}
document.title=data.title+"｜クイズ＆診断";

function addImg(parent,src,cls){
  if(isSafeImg(src)){var img=el("img",cls);img.src=src;img.alt="";parent.appendChild(img);}
}
function resultActions(){
  var row=el("div","action-row");
  var share=el("button","btn","このクイズを共有");share.type="button";
  share.addEventListener("click",function(){
    var payload={title:data.title,text:data.title+" に挑戦してね！",url:location.href};
    if(navigator.share&&(!navigator.canShare||navigator.canShare(payload))){
      navigator.share(payload).catch(function(e){if(e&&e.name==="AbortError")return;copyText(location.href,share);});
    }else{copyText(location.href,share);}
  });
  var make=el("a","btn sub","自分も作る");make.href="/quiz/";
  row.appendChild(share);row.appendChild(make);
  return row;
}

if(data.mode==="card"){
  stage.innerHTML="";
  addImg(stage,data.cover,"cover");
  stage.appendChild(el("h1",null,data.title));
  if(data.desc)stage.appendChild(el("p","lead",data.desc));
  var env=el("button","envelope","✉️");env.type="button";env.setAttribute("aria-label","カードを開く");
  var msg=el("div","card-msg",data.message);
  var openBtn=el("button","btn wide","カードを開く");openBtn.type="button";
  function openCard(){submitResult("メッセージカードを開きました");env.style.display="none";openBtn.style.display="none";msg.style.display="block";}
  env.addEventListener("click",openCard);
  openBtn.addEventListener("click",openCard);
  stage.appendChild(env);stage.appendChild(msg);stage.appendChild(openBtn);
  stage.appendChild(resultActions());
  return;
}

var idx=0,score=0,tally=data.results?data.results.map(function(){return 0;}):[];

function showIntro(){
  stage.innerHTML="";
  addImg(stage,data.cover,"cover");
  stage.appendChild(el("h1",null,data.title));
  if(data.desc)stage.appendChild(el("p","lead",data.desc));
  stage.appendChild(el("p","progress","全 "+data.questions.length+" 問"));
  var nameInput=el("input","name-input");nameInput.type="text";nameInput.placeholder="あなたの名前（任意・作成者に表示されます）";nameInput.maxLength=40;
  stage.appendChild(nameInput);
  var start=el("button","btn wide","スタート");start.type="button";
  start.addEventListener("click",function(){playerName=nameInput.value.trim();answers=[];submitted=false;idx=0;score=0;tally=data.results?data.results.map(function(){return 0;}):[];showQuestion();});
  stage.appendChild(start);
}

function showQuestion(){
  var q=data.questions[idx];
  stage.innerHTML="";
  stage.appendChild(el("p","progress",(idx+1)+" / "+data.questions.length+" 問目"));
  addImg(stage,q.img,"qimg");
  stage.appendChild(el("p","qtext",q.q));
  var box=el("div","choices");
  var feedback=el("div","feedback");
  var next=el("button","btn wide",idx+1<data.questions.length?"次の問題へ":"結果を見る");
  next.type="button";next.style.display="none";
  next.addEventListener("click",function(){idx++;if(idx<data.questions.length)showQuestion();else showResult();});
  var answered=false;
  q.choices.forEach(function(c,ci){
    var b=el("button","choice",c.t);b.type="button";
    b.addEventListener("click",function(){
      if(answered)return;answered=true;
      answers.push({q:q.q,choice:c.t,correct:(data.mode==="quiz"||data.mode==="compat")?(ci===q.answer):null});
      Array.prototype.forEach.call(box.children,function(x){x.disabled=true;});
      if(data.mode==="quiz"||data.mode==="compat"){
        var correct=(ci===q.answer);
        if(correct)score++;
        b.classList.add(correct?"correct":"wrong");
        if(!correct&&box.children[q.answer])box.children[q.answer].classList.add("correct");
        var head=data.mode==="compat"
          ?(correct?"同じ答え！":"違う答えだった")
          :(correct?"正解！":"残念…");
        var ansText=q.choices[q.answer]?q.choices[q.answer].t:"";
        feedback.textContent=head+(data.mode==="compat"?"\n相手の答え："+ansText:"")+(q.exp?"\n"+q.exp:"");
        feedback.className="feedback "+(correct?"ok":"ng");
      }else if(data.mode==="diag"){
        var t=(typeof c.type==="number"&&tally[c.type]!=null)?c.type:0;
        tally[t]++;
        b.classList.add("picked");
        feedback.textContent="選んだね。次へどうぞ！";
        feedback.className="feedback info";
      }else{ /* poll */
        b.classList.add("picked");
        feedback.textContent="「"+c.t+"」を選んだね。";
        feedback.className="feedback info";
      }
      feedback.style.display="block";
      next.style.display="inline-flex";
    });
    box.appendChild(b);
  });
  stage.appendChild(box);
  stage.appendChild(feedback);
  stage.appendChild(next);
}

function showResult(){
  stage.innerHTML="";
  var total=data.questions.length;
  if(data.mode==="quiz"){
    stage.appendChild(el("h1",null,"結果"));
    stage.appendChild(el("div","big-score",score+" / "+total+" 問正解"));
    var rate=total?score/total:0;
    stage.appendChild(el("p","lead",rate===1?"全問正解！すごい！":rate>=0.6?"なかなかの成績！":rate>0?"もう少し！再挑戦してみてね。":"次はきっと正解できるはず！"));
  }else if(data.mode==="compat"){
    var pct=total?Math.round(score/total*100):0;
    stage.appendChild(el("h1",null,"相性チェック結果"));
    stage.appendChild(el("div","big-score",pct+"%"));
    stage.appendChild(el("p","lead",total+"問中 "+score+"問、答えが合いました。"+(pct>=80?"相性ばっちり！":pct>=50?"なかなか合ってるね。":"意外と違うところも多いみたい。")));
  }else if(data.mode==="diag"){
    var best=0;
    tally.forEach(function(v,i){if(v>tally[best])best=i;});
    var r=data.results[best]||{name:"",desc:""};
    stage.appendChild(el("h1",null,"診断結果"));
    stage.appendChild(el("div","result-name",r.name));
    if(r.desc)stage.appendChild(el("p","lead",r.desc));
  }else{ /* poll */
    stage.appendChild(el("h1",null,"投票ありがとう！"));
    stage.appendChild(el("p","lead","回答は作成者に届きます。"));
  }
  var summary=data.mode==="quiz"?(score+" / "+total+" 問正解")
    :data.mode==="compat"?("相性 "+Math.round(score/total*100)+"%")
    :data.mode==="diag"?("診断結果："+((data.results[best]||{}).name||""))
    :"投票しました";
  submitResult(summary);
  var again=el("button","btn sub wide","もう一度遊ぶ");again.type="button";
  again.addEventListener("click",showIntro);
  stage.appendChild(resultActions());
  stage.appendChild(again);
}

showIntro();
})();