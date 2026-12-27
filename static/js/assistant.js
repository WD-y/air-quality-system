/* AI 智能助手：会话持久化 + 多会话管理 */
(function () {
  const STORE_KEY = "airscope:chats";
  const ACTIVE_KEY = "airscope:activeChat."+viewer.id;
  const MAX_CHATS = 20;
  const MAX_MESSAGES = 40;
  const online = viewer.id !== "0";
  let persistence=Promise.resolve();

  function stamp() {
    const date = new Date();
    const pad = (value) => String(value).padStart(2, "0");
    return (
      date.getFullYear() +
      "-" +
      pad(date.getMonth() + 1) +
      "-" +
      pad(date.getDate()) +
      " " +
      pad(date.getHours()) +
      ":" +
      pad(date.getMinutes())
    );
  }

  const app = Vue.createApp({
    data() {
      return {
        city: AirApp.city(),
        input: "",logged:online,qwen:viewer.qwen,
        sending: false,
        restoring: true,
        restoreFailed: false,
        messages: [],
        chats: [],
        activeId: "",
        suggestions: ["明天各区县天气怎么样？", "对比北京、上海、广州近30天的空气质量", "明天适合跑步吗", "各城市空气质量排名", "AQI 等级怎么划分？"],
      };
    },
    computed: {
      activeChat() {
        return this.chats.find((item) => item.id === this.activeId) || null;
      },
    },
    async mounted() {
      await this.restore();
      window.addEventListener("city-change", (event) => {
        this.city = event.detail;
        this.refreshWelcome();
      });
      window.addEventListener("resize", () => this.renderCharts());
    },
    methods: {
      welcome() {
        const total = window.__CITIES__ ? window.__CITIES__.length : 0;
        return (
          "你好，我是 晴知 空气质量助手。已接入全国 " +
          total +
          " 个城市的监测数据、预测模型与天气预报，当前城市为 " +
          this.city +
          "。你可以直接问任意城市，例如「杭州现在的空气质量怎么样」「深圳明天适合出去旅游吗」。"
        );
      },
      refreshWelcome() {
        const first = this.messages && this.messages[0];
        if (first && first.welcome && this.messages.length === 1) {
          first.text = this.welcome();
          this.persist();
        }
      },
      async restore() {
        this.restoring = true;
        this.restoreFailed = false;
        try {
          const stored = online ? (await AirApp.api("/api/preferences/")).chats : JSON.parse(localStorage.getItem(STORE_KEY) || "[]");
          if (!Array.isArray(stored) || stored.some(chat =>
            !Array.isArray(chat?.messages) || chat.messages.some(msg => typeof msg?.text !== "string")
          )) throw new Error("会话格式无效");
          if (!stored.length) {
            this.newChat();
            return;
          }
          this.chats = stored.map((chat) => ({
            id: chat.id || "c" + Date.now() + Math.floor(Math.random() * 1000),
            title: chat.title || "新对话",
            messages: chat.messages,
          }));
          const last = localStorage.getItem(ACTIVE_KEY);
          const target = this.chats.find((item) => item.id === last) || this.chats[0];
          this.activeId = target.id;
          this.messages = target.messages;
          if (!this.messages.length) this.messages.push({ role: "bot", welcome: true, text: this.welcome(), time: stamp() });
          if (this.messages.length === 1 && this.messages[0].welcome) this.messages[0].text = this.welcome();
        } catch (error) {
          this.restoreFailed = true;
        } finally {
          this.restoring = false;
          this.$nextTick(() => this.renderCharts());
          this.scrollBottom();
        }
      },
      newChat() {
        if (this.chats.length >= MAX_CHATS) this.chats.pop();
        const chat = {
          id: "c" + Date.now(),
          title: "新对话",
          messages: [{ role: "bot", text: this.welcome(), time: stamp(), welcome: true }],
        };
        this.chats.unshift(chat);
        this.activeId = chat.id;
        this.messages = chat.messages;
        this.input = "";
        this.persist();
        this.$nextTick(() => {
          this.renderCharts();
          this.scrollBottom();
        });
      },
      switchChat(id) {
        if (this.sending || id === this.activeId) return;
        const chat = this.chats.find((item) => item.id === id);
        if (!chat) return;
        this.activeId = id;
        this.messages = chat.messages;
        localStorage.setItem(ACTIVE_KEY, id);
        this.$nextTick(() => {
          this.renderCharts();
          this.scrollBottom();
        });
      },
      removeChat(id) {
        const index = this.chats.findIndex((item) => item.id === id);
        if (index === -1) return;
        this.chats.splice(index, 1);
        if (!this.chats.length) {
          this.newChat();
          return;
        }
        if (this.activeId === id) {
          const next = this.chats[Math.min(index, this.chats.length - 1)];
          this.activeId = next.id;
          this.messages = next.messages;
          this.$nextTick(() => {
            this.renderCharts();
            this.scrollBottom();
          });
        }
        this.persist();
      },
      persist() {
        try {
          const payload = this.chats.slice(0, MAX_CHATS).map((chat) => ({
            id: chat.id,
            title: chat.title,
            messages: chat.messages.slice(-MAX_MESSAGES),
          }));
          if(online){
            const chats=JSON.parse(JSON.stringify(payload));
            persistence=persistence.then(()=>AirApp.post("/api/preferences/",{chats})).catch(e=>AirApp.toast("会话未保存："+e.message));
          }else localStorage.setItem(STORE_KEY, JSON.stringify(payload));
          localStorage.setItem(ACTIVE_KEY, this.activeId);
        } catch (error) {
          /* 本地存储超限时静默跳过，不影响当前对话 */
        }
      },
      markdown(value) {
        const el=document.createElement("span");
        el.textContent=value;
        return el.innerHTML.replace(/^\s*###? (.+)$/gm,"<strong>$1</strong>")
          .replace(/\*\*([^*\n]+)\*\*/g,"<strong>$1</strong>").replace(/^- /gm,"• ");
      },
      async ask(text) {
        const question = (typeof text === "string" ? text : this.input).trim();
        if (!question || this.sending) return;
        this.input = "";
        const history = this.messages
          .filter((item) => item.text && !item.welcome)
          .slice(-8)
          .map((item) => ({ role: item.role === "user" ? "user" : "assistant", text: item.text }));
        const chat = this.chats.find((item) => item.id === this.activeId);
        if (chat && !this.messages.some((item) => item.role === "user")) {
          chat.title = question.slice(0, 18);
        }
        this.messages.push({ role: "user", text: question, time: stamp() });
        this.persist();
        this.sending = true;
        this.scrollBottom();
        const messages=this.messages;
        messages.push({role:"bot",text:"",time:stamp()});
        const bot=messages[messages.length-1];
        try{
          const response=await fetch("/api/assistant/",{method:"POST",headers:AirApp.headers,
            body:JSON.stringify({question,city:this.city,history,stream:true})});
          let result;
          if((response.headers.get("content-type")||"").includes("ndjson")){
            const reader=response.body.getReader(), decoder=new TextDecoder();
            let pending="";
            while(true){
              const {value,done}=await reader.read();
              if(done)break;
              const lines=(pending+decoder.decode(value,{stream:true})).split("\n");pending=lines.pop();
              for(const line of lines){
                const item=JSON.parse(line);
                if(item.delta){bot.text+=item.delta;this.scrollBottom()}else result=item;
              }
            }
          }else result=await response.json();
          if(!response.ok||!result)throw new Error(result?.detail||"请求中断");
          Object.assign(bot,{text:result.answer,chart:result.chart,engine:result.engine,weather:result.weather});
          if(result.suggestions?.length)this.suggestions=result.suggestions;
        }catch(e){bot.text="回答失败："+e.message}
        finally{
          this.sending=false;this.persist();
          this.$nextTick(()=>{this.renderCharts();this.scrollBottom()});
        }
      },
      scrollBottom() {
        this.$nextTick(() => {
          const body = this.$refs.chatBody;
          if (!body) return;
          const last = body.lastElementChild;
          if (last?.querySelector(".district-weather") && last.offsetHeight > body.clientHeight - 28) {
            body.scrollTop += last.getBoundingClientRect().top - body.getBoundingClientRect().top - 12;
          } else {
            body.scrollTop = body.scrollHeight;
          }
        });
      },
      renderCharts() {
        const nodes = document.querySelectorAll(".msg-chart");
        nodes.forEach((node) => {
          const index = Number(node.getAttribute("data-chart-index"));
          const message = this.messages[index];
          if (!message || !message.chart) return;
          const chart = message.chart;
          if (chart.type === "trend") {
            const colors = ["#068579","#de8d27","#3773bc","#ac56a0","#c95562","#256673"];
            Charts.line(node, {
              times: chart.times,
              series: chart.series.map((item, order) => ({
                name: item.name,
                data: item.data,
                color: colors[order] || "#b37feb",
              })),
            });
          } else if (chart.type === "forecast") {
            Charts.forecast(node, chart);
          } else if (chart.type === "bar") {
            Charts.bar(node, {
              labels: chart.names,
              values: chart.values,
              colors: chart.values.map((value) => {
                if (value <= 50) return Charts.LEVEL_COLORS["优"];
                if (value <= 100) return Charts.LEVEL_COLORS["良"];
                if (value <= 150) return Charts.LEVEL_COLORS["轻度污染"];
                return Charts.LEVEL_COLORS["中度污染"];
              }),
              unit: "AQI",
            });
          } else if (chart.type === "correlation") {
            Charts.heatmap(node, { labels: chart.labels, values: chart.values });
          }
        });
      },
    },
  });
  app.mount("#assistantApp");
})();
