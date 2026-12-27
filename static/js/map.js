let geo,china;
Vue.createApp({
 data:()=>({rows:[],province:"",dark:window.__ACTIVE__==="screen",metric:"aqi",clock:"",city:AirApp.city(),offset:0,
 labels:{aqi:"AQI",pm25:"PM2.5",pm10:"PM10",o3:"O₃"},mode:"低值",error:"",info:"",
 bins:["优","良","轻度污染","中度污染","重度污染","严重污染"],
 colors:["#0eb889","#f1bd3d","#fb863a","#ed4858","#a564c3","#941c56"]}),
 computed:{
  provinces(){return [...new Set(this.rows.map(r=>r.province))].sort()},
  list(){return this.rows.filter(r=>!this.province||r.province===this.province)},
  ordered(){const k=this.mode==="AQI 改善"?"change":this.metric;return this.list.filter(r=>r[k]!=null).sort((a,b)=>(this.mode==="低值"?1:-1)*(a[k]-b[k]))},
  ratio(){return Math.round(100*this.list.filter(r=>r.aqi<=100).length/(this.list.length||1))},
  mean(){return (this.list.reduce((s,r)=>s+r.aqi,0)/(this.list.length||1)).toFixed(1)},
  selected(){return this.rows.find(r=>r.city===this.city)}
 },
 watch:{metric:"draw",offset:"load",province(){if(this.list.length&&!this.list.includes(this.selected))this.pick(this.list[0].city);this.draw()}},
 async mounted(){
  this.clock=new Date().toLocaleTimeString();setInterval(()=>this.clock=new Date().toLocaleTimeString(),1000);
  try{
   china=await AirApp.api(document.getElementById("atlas").dataset.mapUrl);
   geo=echarts.init(this.$refs.geo);
   geo.on("click",p=>{if(p.data?.city)this.pick(p.data.city);else if(this.provinces.includes(p.name))this.province=p.name});
   window.addEventListener("resize",()=>geo.resize());
   window.addEventListener("city-change",e=>{if(this.province&&this.province!==this.rows.find(r=>r.city===e.detail)?.province)this.province="";this.city=e.detail;this.draw();this.trend()});
   await this.load();
   if(this.rows.length < AirApp.cities.length/2){
     const prior=await AirApp.api("/api/cities/",{offset:1});
     if(prior.ranking.length>this.rows.length)this.offset=1;
   }
   if(this.dark)setInterval(()=>this.load(),300000);
  }catch(e){this.error=e.message}
 },
 methods:{
  async load(){
   try{
    const offset=this.offset;
    const r=await AirApp.api("/api/cities/",{offset});
    if(this.offset!==offset)return;
    this.rows=r.ranking;this.error="";
    if(!this.selected&&this.list.length)this.city=this.list[0].city;
    this.draw();this.trend()
   }catch(e){this.error=e.message}
  },
  full(){if(document.fullscreenElement)document.exitFullscreen();else document.querySelector(".main").requestFullscreen()},
  reset(){this.province="";this.draw()},
  pick(c){if(c!==AirApp.city())AirApp.setCity(c);else{this.city=c;this.draw();this.trend()}},
  async trend(){
   const city=this.city,offset=this.offset;
   try{
    if(offset){
      this.info="";
      const r=await AirApp.api("/api/compare/",{cities:city,hours:192});
      const a=r.series[0],end=this.selected?.end;
      if(!a||city!==this.city||offset!==this.offset)return;
      const n=a.times.filter(t=>t<=end).length;
      Charts.line(this.$refs.trend,{times:a.times.slice(Math.max(0,n-24),n),series:[{name:"AQI",data:a.aqi.slice(Math.max(0,n-24),n),color:"#27afad"}]})
    }else{
      const r=await AirApp.api("/api/forecast/",{city});
      if(city!==this.city||offset!==this.offset)return;
      this.info=r.model.algorithm+(r.stale?" · 历史起点":"");
      Charts.forecast(this.$refs.trend,r)
    }
   }catch(e){this.info=e.message}
  },
  draw(){
   if(!geo)return;
   const features=china.features.filter(f=>f.properties.name===this.province);
   echarts.registerMap("cn",this.province && features.length?{type:"FeatureCollection",features}:china);
   const k=this.metric,d=this.dark;
   const scale={aqi:[50,100,150,200,300],pm25:[35,60,115,150,250],pm10:[50,120,250,350,420],o3:[160,200,300,400,800]}[k];
   const data=this.list.filter(r=>r[k]!=null).map(r=>{
    const i=scale.findIndex(n=>r[k]<=n);
    return {name:r.city,city:r.city,value:[...r.coords,r[k]],itemStyle:{color:this.colors[i<0?5:i]}}
   });
   geo.setOption({
    tooltip:{trigger:"item",renderMode:"richText",formatter:p=>p.data?.city?p.name+"   "+this.labels[k]+"  "+p.value[2]:p.name},
    geo:{map:"cn",roam:true,scaleLimit:{min:1,max:14},layoutCenter:["50%","50%"],layoutSize:"98%",
     itemStyle:{areaColor:d?"#103d55":"#e1f0f2",borderColor:d?"#427691":"#95c4ca",borderWidth:1.2},
     emphasis:{itemStyle:{areaColor:d?"#225f79":"#b5e2df"},label:{color:d?"white":"#164855"}}},
    series:[{type:"scatter",coordinateSystem:"geo",data,symbolSize:this.province?11:8,
      itemStyle:{opacity:.92,borderWidth:1,borderColor:d?"#173944":"white"},
      label:{show:!!this.province,position:"right",formatter:"{b}",color:d?"#dcfbff":"#234353"},labelLayout:{hideOverlap:true}},
      {type:"effectScatter",coordinateSystem:"geo",symbolSize:14,data:data.filter(r=>r.city===this.city),
      label:{show:true,formatter:"{b}",backgroundColor:"#112f42",color:"white",padding:5,borderRadius:4,position:"top"}}]
   },true)
  }
 }
}).mount("#atlas")
