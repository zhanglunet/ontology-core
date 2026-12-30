/* 首页的三维图：共享定义、编号、叫法、仓库，一层一种。名称是按钮，叠在画着层和线的 SVG 上。
   做法来自 https://github.com/zhanglunet/req-code-kb 的 object-map.js（MIT）。数据在 index.html 的 #map-data 里。 */
(function () {
  'use strict';
  var box = document.getElementById('map');
  if (!box) return;
  var data = JSON.parse(document.getElementById('map-data').textContent);
  var stage = box.querySelector('.map-stage'), svg = box.querySelector('svg'), about = box.querySelector('.map-about');
  var LAYERS = [['concept', '共享的定义', '它是什么'], ['thing', '稳定编号', '到底是哪一个'],
                ['name', '各处的叫法', '系统里怎么写'], ['repo', '各自的仓库', '数据留在原地']];
  var COLUMNS = [4, 3, 4, 2], NARROW = 640, GAP = 34;
  var still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var nodes = [], links = [], byId = {}, W = 0, H = 0;

  function add(layer, one) {
    var el = document.createElement('button');
    el.type = 'button';
    el.className = 'map-node map-' + LAYERS[layer][0];
    el.textContent = one.label;
    stage.appendChild(el);
    var node = { layer: layer, one: one, el: el };
    // 刚拖动过就不算点击；detail 为 0 是键盘按的，照常选中。
    el.addEventListener('click', function (e) { e.stopPropagation(); if (!dragged || e.detail === 0) select(node); });
    nodes.push(node);
    if (one.id) byId[one.id] = node;
    return node;
  }
  function make(tag, cls) {
    var el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    el.setAttribute('class', cls);
    svg.appendChild(el);
    return el;
  }

  var planes = LAYERS.map(function (layer) {
    var name = document.createElement('div'), head = document.createElement('b'), text = document.createElement('span');
    name.className = 'map-title map-' + layer[0] + '-c';
    head.textContent = layer[1];
    text.textContent = layer[2];
    name.append(head, text);
    stage.appendChild(name);
    return { name: name };
  });
  for (var i = 3; i >= 0; i--) planes[i].shape = make('polygon', 'map-plane map-' + LAYERS[i][0] + '-c');

  data.concepts.forEach(function (one) { add(0, one); });
  data.things.forEach(function (one) { add(1, one); });
  data.names.forEach(function (one) { add(2, one); });
  data.repos.forEach(function (one) { add(3, one); });
  nodes.forEach(function (n) {
    if (n.layer === 1) {
      links.push({ a: byId[n.one.type], b: n });
      n.one.relations.forEach(function (r) { links.push({ a: n, b: byId[r.to] }); });
    }
    if (n.layer === 2) links.push({ a: byId[n.one.thing], b: n }, { a: n, b: byId[n.one.repo] });
  });
  links.forEach(function (one) { one.el = make('path', 'map-line' + (one.a.layer === one.b.layer ? ' map-same' : '')); });

  // 每个名称在自己那一层的位置，x 和 z 都在 -1 到 1 之间。
  function place() {
    LAYERS.forEach(function (_, layer) {
      var own = nodes.filter(function (n) { return n.layer === layer; });
      var cols = W < NARROW ? Math.min(3, COLUMNS[layer]) : COLUMNS[layer], rows = Math.ceil(own.length / cols);
      own.forEach(function (n, i) {
        var r = Math.floor(i / cols), shift = rows > 1 && r % 2 ? 0.16 : 0;
        n.x = cols > 1 ? (i % cols) / (cols - 1) * 1.36 - 0.76 + shift : 0;
        n.z = rows > 1 ? r / (rows - 1) * 1.5 - 0.75 : 0;
      });
    });
  }

  // 平面：一层一条带子，名称放不下就换行。
  function flat() {
    var y = 0, narrow = W < NARROW, left = narrow ? 12 : 128, gap = 10;
    LAYERS.forEach(function (_, layer) {
      var rows = [[]], width = 0, room = W - left - 14;
      nodes.filter(function (n) { return n.layer === layer; }).forEach(function (n) {
        if (width + n.w > room && rows[rows.length - 1].length) { rows.push([]); width = 0; }
        rows[rows.length - 1].push(n);
        width += n.w + gap;
      });
      var head = narrow ? 34 : 16, top = y;
      rows.forEach(function (row, r) {
        var used = row.reduce(function (sum, n) { return sum + n.w; }, 0);
        var space = Math.min(60, (room - used) / (row.length + 1)), x = left + (room - used - space * (row.length - 1)) / 2;
        row.forEach(function (n) { n.fx = x + n.w / 2; n.fy = top + head + 16 + r * 42; x += n.w + space; });
      });
      var bottom = top + head + rows.length * 42 + 6;
      planes[layer].flat = [[2, bottom], [W - 2, bottom], [W - 2, top], [2, top]];
      planes[layer].at = narrow ? [14, top + 8] : [16, (top + bottom) / 2 - 20];
      y = bottom + GAP;
    });
    return y - GAP;
  }

  var turn = stage.clientWidth < NARROW ? -0.26 : -0.38, tilt = 0.42, mix = 1, mode = '3d', chosen = null, lit = null;
  var CORNERS = [[-1.06, 1.06], [1.06, 1.06], [1.06, -1.06], [-1.06, -1.06]], fit = { k: 1, x: 0, y: 0 };

  function space(x, layer, z) {
    var narrow = W < NARROW, wide = narrow ? W * 0.38 : Math.min(W * 0.37, 400), deep = narrow ? 128 : 150;
    var X = x * wide, Y = (layer - 1.5) * (narrow ? 178 : 160), Z = -z * deep;
    var x1 = X * Math.cos(turn) + Z * Math.sin(turn), z1 = -X * Math.sin(turn) + Z * Math.cos(turn);
    var y1 = Y * Math.cos(tilt) - z1 * Math.sin(tilt), z2 = Y * Math.sin(tilt) + z1 * Math.cos(tilt);
    var s = 1300 / (1300 + z2);
    return [x1 * s, y1 * s, s];
  }
  // 不管怎么转，四层都留在画面里。
  function measure() {
    var x = [], y = [], narrow = W < NARROW, left = narrow ? 14 : 112, right = narrow ? 14 : 40, top = narrow ? 40 : 18;
    LAYERS.forEach(function (_, layer) {
      CORNERS.forEach(function (c) { var p = space(c[0], layer, c[1]); x.push(p[0]); y.push(p[1]); });
    });
    var x0 = Math.min.apply(null, x), x1 = Math.max.apply(null, x), y0 = Math.min.apply(null, y), y1 = Math.max.apply(null, y);
    fit.k = Math.min(1, (W - left - right) / (x1 - x0), (H - top - 18) / (y1 - y0));
    fit.x = (left + W - right) / 2 - fit.k * (x0 + x1) / 2;
    fit.y = (top + H - 18) / 2 - fit.k * (y0 + y1) / 2;
  }
  function project(x, layer, z) {
    var p = space(x, layer, z);
    return [fit.x + p[0] * fit.k, fit.y + p[1] * fit.k, p[2] * Math.max(0.88, fit.k)];
  }
  function between(a, b) { return a + (b - a) * mix; }

  function draw() {
    measure();
    planes.forEach(function (plane, layer) {
      var corners = CORNERS.map(function (c) { return project(c[0], layer, c[1]); });
      plane.shape.setAttribute('points', corners.map(function (p, i) {
        return between(plane.flat[i][0], p[0]).toFixed(1) + ',' + between(plane.flat[i][1], p[1]).toFixed(1);
      }).join(' '));
      var low = corners.reduce(function (a, b) { return b[0] < a[0] ? b : a; }), narrow = W < NARROW;
      var x = Math.max(4, Math.min(low[0] - (narrow ? 0 : 104), W - (narrow ? 200 : 110))), y = low[1] - (narrow ? 46 : 20);
      plane.name.style.transform = 'translate(' + between(plane.at[0], x).toFixed(1) + 'px,' + between(plane.at[1], y).toFixed(1) + 'px)';
    });
    nodes.forEach(function (n) {
      var p = project(n.x, n.layer, n.z), half = n.el.offsetWidth / 2 + 2;
      n.px = Math.max(half, Math.min(W - half, between(n.fx, p[0])));
      n.py = between(n.fy, p[1]);
      n.el.style.transform = 'translate(-50%,-50%) translate(' + n.px.toFixed(1) + 'px,' + n.py.toFixed(1) + 'px) scale(' + between(1, p[2]).toFixed(3) + ')';
      n.el.style.zIndex = Math.round(p[2] * 100) + (lit && lit.nodes.indexOf(n) >= 0 ? 200 : 0);
    });
    links.forEach(function (one) {
      // 同一层里的线弯一点，免得看起来连着中间路过的那个。
      var a = one.a, b = one.b, bow = a.layer === b.layer ? Math.abs(a.px - b.px) * 0.28 : 0;
      one.el.setAttribute('d', 'M' + a.px.toFixed(1) + ' ' + a.py.toFixed(1) + 'Q' + ((a.px + b.px) / 2).toFixed(1) + ' ' +
        ((a.py + b.py) / 2 - bow).toFixed(1) + ' ' + b.px.toFixed(1) + ' ' + b.py.toFixed(1));
    });
  }

  // 点中一个：先找到它对应的编号，再带上这些编号的定义；叫法和仓库只带说得上的。
  function near(node) {
    var on = [node], lines = [];
    function take(one) { lines.push(one); on.push(one.a, one.b); }
    function touching(n) { return links.filter(function (one) { return one.a === n || one.b === n; }); }
    if (node.layer === 0) touching(node).forEach(function (one) { take(one); namesOf(one.b).forEach(take); });
    if (node.layer === 1) {
      touching(node).forEach(take);
      namesOf(node).forEach(function (one) { touching(one.b).forEach(take); });
    }
    if (node.layer === 2) {
      touching(node).forEach(take);
      take(links.filter(function (one) { return one.b === byId[node.one.thing] && one.a.layer === 0; })[0]);
    }
    if (node.layer === 3) touching(node).forEach(function (one) { take(one); touching(one.a).forEach(function (up) { if (up.a.layer === 1) take(up); }); });
    function namesOf(thing) { return links.filter(function (one) { return one.a === thing && one.b.layer === 2; }); }
    return { nodes: on, lines: lines };
  }

  function row(list, head, text) {
    var dt = document.createElement('dt'), dd = document.createElement('dd');
    dt.textContent = head;
    dd.textContent = text;
    list.append(dt, dd);
  }
  function label(id) { return byId[id].one.label; }
  function names(key, id, say) { return data.names.filter(function (n) { return n[key] === id; }).map(say).join('，'); }

  function related(one) {
    var out = one.relations.map(function (r) { return r.say + label(r.to); });
    data.things.forEach(function (t) {
      t.relations.forEach(function (r) { if (r.to === one.id) out.push(r.back + t.label); });
    });
    return out.join('，');
  }

  function describe(node) {
    about.textContent = '';
    if (!node) {
      about.textContent = data.things.length + ' 件事物，在 ' + data.repos.length + ' 个仓库里有 ' + data.names.length + ' 种叫法。点一个名称看细节。';
      return;
    }
    var title = document.createElement('h3'), list = document.createElement('dl'), one = node.one;
    title.textContent = one.label;
    if (node.layer === 0) {
      var own = data.things.filter(function (t) { return t.type === one.id; });
      row(list, '英文名', one.id);
      row(list, '能连到什么', one.links);
      row(list, '例子里有', own.length ? own.map(function (t) { return t.label; }).join('、') : '这个例子没有用到');
      row(list, '放在哪里', '公共核心，所有仓库共用这一份');
    } else if (node.layer === 1) {
      row(list, '是什么', label(one.type) + '：' + one.about);
      row(list, '完整编号', one.id);
      row(list, '各处怎么叫', names('thing', one.id, function (n) { return label(n.repo) + '写“' + n.label + '”'; }));
      row(list, '和谁有关', related(one));
      row(list, '依据在哪', one.evidence);
      row(list, '时间、版本、权限', one.recorded_at + '，第 ' + one.version + ' 版，' + one.data_scope + '可看');
    } else if (node.layer === 2) {
      row(list, '写在哪里', label(one.repo));
      row(list, '其实是', label(one.thing) + '，' + byId[one.thing].one.about);
      row(list, '别处还叫', data.names.filter(function (n) { return n.thing === one.thing && n !== one; })
        .map(function (n) { return label(n.repo) + '的“' + n.label + '”'; }).join('，') || '没有别的叫法');
      row(list, '怎么对上的', '人确认过一次，记在对照表里');
    } else {
      row(list, '里面提到', names('repo', one.id, function (n) { return '“' + n.label + '”是' + label(n.thing); }));
      row(list, '谁能看', one.scope);
      row(list, '数据搬家吗', '不搬，只用编号和别的仓库对上');
    }
    about.append(title, list);
  }

  function select(node) {
    chosen = node === chosen ? null : node;
    lit = chosen && near(chosen);
    box.classList.toggle('chosen', !!chosen);
    nodes.forEach(function (n) {
      n.el.classList.toggle('on', !!lit && lit.nodes.indexOf(n) >= 0);
      n.el.setAttribute('aria-pressed', String(n === chosen));
    });
    links.forEach(function (one) { one.el.classList.toggle('on', !!lit && lit.lines.indexOf(one) >= 0); });
    describe(chosen);
    draw();
  }

  function size() {
    W = stage.clientWidth;
    box.dataset.view = 'flat';
    nodes.forEach(function (n) { n.w = n.el.offsetWidth; });
    box.dataset.view = mode;
    place();
    var high = flat();
    H = mode === '3d' ? (W < NARROW ? 600 : 620) : high;
    stage.style.height = H + 'px';
    draw();
  }

  var moving = 0;
  function animate(time, step) {
    cancelAnimationFrame(moving);
    if (still) { step(1); draw(); return; }
    var start = null;
    moving = requestAnimationFrame(function tick(now) {
      start = start === null ? now : start;
      var part = Math.min(1, (now - start) / time);
      step(part);
      draw();
      if (part < 1) moving = requestAnimationFrame(tick);
    });
  }

  box.querySelectorAll('[data-mode]').forEach(function (button) {
    button.addEventListener('click', function () {
      if (mode === button.dataset.mode) return;
      mode = button.dataset.mode;
      box.querySelectorAll('[data-mode]').forEach(function (b) { b.setAttribute('aria-pressed', String(b === button)); });
      size();
      var from = mix, to = mode === '3d' ? 1 : 0;
      animate(600, function (part) { mix = from + (to - from) * (1 - Math.pow(1 - part, 3)); });
    });
  });

  // touch-action 是 pan-y：手指上下划仍然是滚动页面。
  var down = null, dragged = false;
  stage.addEventListener('pointerdown', function (e) {
    dragged = false;
    if (mode === '3d' && e.button === 0) down = { x: e.clientX, y: e.clientY, id: e.pointerId };
  });
  window.addEventListener('pointermove', function (e) {
    if (!down || e.pointerId !== down.id) return;
    var dx = e.clientX - down.x, dy = e.clientY - down.y;
    if (!dragged && Math.abs(dx) + Math.abs(dy) < 6) return;
    dragged = true;
    cancelAnimationFrame(moving);
    mix = 1;
    turn += dx * 0.006;
    if (e.pointerType !== 'touch') tilt = Math.max(0.12, Math.min(0.95, tilt + dy * 0.004));
    down.x = e.clientX;
    down.y = e.clientY;
    draw();
  });
  ['pointerup', 'pointercancel'].forEach(function (name) { window.addEventListener(name, function () { down = null; }); });
  stage.addEventListener('click', function () { if (!dragged && chosen) select(chosen); });

  size();
  select(byId[data.things[0].id]);
  if (window.ResizeObserver) new ResizeObserver(function () { if (stage.clientWidth !== W) size(); }).observe(stage);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(size);

  // 第一次看到时慢慢转一下，让人知道它是立体的。
  if (!still && window.IntersectionObserver) {
    var watch = new IntersectionObserver(function (seen) {
      if (!seen[0].isIntersecting) return;
      watch.disconnect();
      if (mode !== '3d' || dragged) return;
      var from = turn;
      animate(4500, function (part) { turn = from + Math.sin(part * Math.PI * 2) * 0.35; });
    }, { threshold: 0.4 });
    watch.observe(stage);
  }
})();
