Vue.createApp({
  data:()=>({d:null, f:null, city:AirApp.city(), favorites:viewer.favorites||[], group:viewer.audience||"普通市民",
    error:"", range:72, reason:"正在读取预测…",
    fields:[["temperature","气温","°C"],["humidity","相对湿度","%"],["wind_speed","风速","m/s"],["wind_direction","风向","°"],["precipitation","降水","mm"]]}),
  computed:{
    recommendation(){
      if(this.stale) return "数据待更新";
      if(this.d.current.aqi >= (viewer.threshold||101)) return "已达到提醒阈值";
      return this.d.current.aqi<=50?"空气清新，适合出行":this.d.current.level+" · 留意空气变化";
    },
    stale(){return Date.now()-Date.parse(this.d.updated_at.replace(" ","T")+":00+08:00")>7200000},
    extra(){return this.group!=="普通市民"?"请关注敏感人群对空气变化的反应。":"关注沿途空气变化，及时调整计划。"},
    best(){
      if(!this.f||this.f.stale||!this.f.model.id||this.f.model.improvement<=0) return "";
      const src=this.f.forecast;
      const entries=src.times.map((t,i)=>[t,src.aqi[i]]).filter(([t])=>+t.slice(6,8)>=7&&+t.slice(6,8)<=20);
      if(!entries.length || Math.max(...entries.map(e=>e[1]))===Math.min(...entries.map(e=>e[1])))return "";
      const [t,x]=entries.sort((a,b)=>a[1]-b[1])[0];
      return t+" · AQI "+x;
    }
  },
  mounted(){
    this.load();
    window.addEventListener("city-change",e=>{this.city=e.detail;this.load()});
  },
  methods:{
    go:AirApp.setCity,
    async load(){
      const city=this.city;
      this.d=this.f=null;this.error="";
      if(!city){this.error="还没有城市数据，请先运行数据初始化。";return}
      try {
        const result=await AirApp.api("/api/overview/",{city,hours:168});
        if(this.city!==city)return;
        this.d=result;this.$nextTick(this.draw);
        if(viewer.id!=="0")AirApp.post("/api/preferences/",{city}).catch(e=>AirApp.toast(e.message));
      } catch(e){this.error=e.message;return}
      try {
        const result=await AirApp.api("/api/forecast/",{city});
        if(this.city!==city)return;
        this.f=result;
        this.reason=result.stale?"数据较旧，暂停出行时段推荐":!result.model.id?"使用基线，暂无优选时段":result.model.improvement<=0?"预测未优于基线，暂无优选时段":"预测变化不明显，暂无优选时段";
        this.$nextTick(this.draw);
      } catch(e){this.reason=e.message}
    },
    draw(){
      const {trend,daily}=this.d;
      Charts.line(this.$refs.trend,{times:trend.times.slice(-this.range),series:[{name:"监测归档",data:trend.aqi.map((x,i)=>trend.sources[i]==="archive"?x:null).slice(-this.range),color:"#058777"},
        {name:"模型估算",data:trend.aqi.map((x,i)=>trend.sources[i]==="open-meteo"?x:null).slice(-this.range),color:"#3b77ba"}]});
      Charts.bar(this.$refs.daily,{labels:daily.dates.map(d=>d.slice(5)),values:daily.aqi,colors:daily.aqi.map(x=>x<=50?"#11ac8d":x<=100?"#e6b233":"#e88b4a"),unit:"AQI"});
      if(this.f&&this.$refs.future)Charts.forecast(this.$refs.future,this.f);
    }
  }
}).mount("#dashboardApp")
