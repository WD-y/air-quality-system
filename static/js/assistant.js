/* AI 智能助手：会话持久化 + 多会话管理 */
(function () {
  const STORE_KEY = "airscope:chats";
  const ACTIVE_KEY = "airscope:activeChat";
  const MAX_CHATS = 20;
  const MAX_MESSAGES = 40;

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
        input: "",
        sending: false,
        messages: [],
        chats: [],
        activeId: "",
        suggestions: ["当前空气质量怎么样？", "明天适合跑步吗", "各城市空气质量排名", "AQI 等级怎么划分？"],
      };
    },
    computed: {
      activeChat() {
        return this.chats.find((item) => item.id === this.activeId) || null;
      },
    },
    mounted() {
      this.restore();
      window.addEventListener("city-change", (event) => {
        this.city = event.detail;
        this.refreshWelcome();
      });
      window.addEventListener("resize", () => this.renderCharts());
      this.$nextTick(() => this.renderCharts());
    },
    methods: {
      welcome() {
        const total = window.__CITIES__ ? window.__CITIES__.length : 0;
        return (
          "你好，我是 AirScope 空气质量助手。已接入全国 " +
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
      restore() {
        let stored = [];
        try {
          stored = JSON.parse(localStorage.getItem(STORE_KEY) || "[]") || [];
        } catch (error) {
          stored = [];
        }
        if (Array.isArray(stored) && stored.length) {
          this.chats = stored.map((chat) => ({
            id: chat.id || "c" + Date.now() + Math.floor(Math.random() * 1000),
            title: chat.title || "新对话",
            messages: Array.isArray(chat.messages) ? chat.messages : [],
          }));
          const last = localStorage.getItem(ACTIVE_KEY);
          const target = this.chats.find((item) => item.id === last) || this.chats[0];
          this.activeId = target.id;
          this.messages = target.messages;
        } else {
          this.newChat();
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
          localStorage.setItem(STORE_KEY, JSON.stringify(payload));
          localStorage.setItem(ACTIVE_KEY, this.activeId);
        } catch (error) {
          /* 本地存储超限时静默跳过，不影响当前对话 */
        }
      },
      ask(text) {
        const question = (typeof text === "string" ? text : this.input).trim();
        if (!question || this.sending) return;
        this.input = "";
        const history = this.messages
          .filter((item) => item.text && !item.chart)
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
        AirApp.post("/api/assistant/", { question: question, city: this.city, history: history })
          .then((result) => {
            this.messages.push({
              role: "bot",
              text: result.answer,
              chart: result.chart || null,
              engine: result.engine || "",
              time: stamp(),
            });
            if (result.suggestions && result.suggestions.length) {
              this.suggestions = result.suggestions;
            }
            this.sending = false;
            this.persist();
            this.$nextTick(() => {
              this.renderCharts();
              this.scrollBottom();
            });
          })
          .catch((error) => {
            this.messages.push({ role: "bot", text: "抱歉，回答失败：" + error.message, time: stamp() });
            this.sending = false;
            this.persist();
            this.$nextTick(() => this.scrollBottom());
          });
      },
      scrollBottom() {
        this.$nextTick(() => {
          const body = this.$refs.chatBody;
          if (body) body.scrollTop = body.scrollHeight;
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
            const colors = ["#3ddcff", "#ffc861"];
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
