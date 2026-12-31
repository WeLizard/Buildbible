/**
 * BuildBible Modular Node Graph Engine
 * Powers interactive visual nodes for:
 * 1. 3D Motion & Animation State Machine / Blend Tree
 * 2. Task DAG & Pipeline Workflows
 * 3. Tool & Dataflow Assembler
 */

export class NodeGraphEngine {
  constructor(options = {}) {
    this.container = options.container;
    this.svg = options.svg;
    this.layer = options.layer;
    this.onEvaluation = options.onEvaluation || (() => {});

    this.panX = 40;
    this.panY = 40;
    this.zoom = 1.0;

    this.nodes = new Map();
    this.wires = []; // { id, fromNode, fromSocket, toNode, toSocket, pathEl }
    this.selectedNodeId = null;

    this.draggingNode = null;
    this.dragOffset = { x: 0, y: 0 };
    this.isPanning = false;
    this.panStart = { x: 0, y: 0 };

    this.connectingSocket = null; // { nodeId, socketName, isOutput, x, y }
    this.tempWire = null;

    if (this.layer) this.layer.style.transformOrigin = '0 0';
    if (this.svg) this.svg.style.transformOrigin = '0 0';

    this.init();
  }

  init() {
    this.setupPanAndZoom();
    this.setupGlobalEvents();
    this.updateTransform();
  }

  setupPanAndZoom() {
    this.container.addEventListener('pointerdown', (e) => {
      // Pan on middle click or left click on empty canvas
      if (e.button === 1 || (e.button === 0 && (e.target === this.container || e.target === this.svg || e.target === this.layer))) {
        this.isPanning = true;
        this.panStart = { x: e.clientX - this.panX, y: e.clientY - this.panY };
        this.container.style.cursor = 'grabbing';
      }
    });

    this.container.addEventListener('wheel', (e) => {
      e.preventDefault();
      const zoomFactor = e.deltaY < 0 ? 1.08 : 0.92;
      const newZoom = Math.max(0.4, Math.min(2.0, this.zoom * zoomFactor));

      const rect = this.container.getBoundingClientRect();
      const mouseX = e.clientX - rect.left;
      const mouseY = e.clientY - rect.top;

      this.panX = mouseX - (mouseX - this.panX) * (newZoom / this.zoom);
      this.panY = mouseY - (mouseY - this.panY) * (newZoom / this.zoom);
      this.zoom = newZoom;

      this.updateTransform();
    }, { passive: false });
  }

  setupGlobalEvents() {
    window.addEventListener('pointermove', (e) => {
      if (this.isPanning) {
        this.panX = e.clientX - this.panStart.x;
        this.panY = e.clientY - this.panStart.y;
        this.updateTransform();
      } else if (this.draggingNode) {
        const rect = this.container.getBoundingClientRect();
        const mouseX = (e.clientX - rect.left - this.panX) / this.zoom;
        const mouseY = (e.clientY - rect.top - this.panY) / this.zoom;

        const node = this.nodes.get(this.draggingNode);
        if (node) {
          node.x = Math.round(mouseX - this.dragOffset.x);
          node.y = Math.round(mouseY - this.dragOffset.y);
          node.el.style.transform = `translate(${node.x}px, ${node.y}px)`;
          this.updateWires();
        }
      } else if (this.connectingSocket) {
        const rect = this.container.getBoundingClientRect();
        const mouseX = (e.clientX - rect.left - this.panX) / this.zoom;
        const mouseY = (e.clientY - rect.top - this.panY) / this.zoom;

        if (this.connectingSocket.isOutput) {
          this.drawTempWire(this.connectingSocket.x, this.connectingSocket.y, mouseX, mouseY);
        } else {
          this.drawTempWire(mouseX, mouseY, this.connectingSocket.x, this.connectingSocket.y);
        }
      }
    });

    window.addEventListener('pointerup', (e) => {
      if (this.isPanning) {
        this.isPanning = false;
        this.container.style.cursor = 'default';
      }
      if (this.draggingNode) {
        this.draggingNode = null;
      }
      if (this.connectingSocket) {
        if (this.tempWire) {
          this.tempWire.remove();
          this.tempWire = null;
        }
        this.connectingSocket = null;
      }
    });
  }

  updateTransform() {
    this.layer.style.transform = `translate(${this.panX}px, ${this.panY}px) scale(${this.zoom})`;
    this.svg.style.transform = `translate(${this.panX}px, ${this.panY}px) scale(${this.zoom})`;
    this.updateWires();
  }

  centerView() {
    this.panX = 60;
    this.panY = 60;
    this.zoom = 1.0;
    this.updateTransform();
  }

  addNode(data) {
    const id = data.id || `node_${Date.now()}_${Math.floor(Math.random() * 1000)}`;
    const x = data.x !== undefined ? data.x : 60;
    const y = data.y !== undefined ? data.y : 60;

    const el = document.createElement('div');
    el.className = `graph-node type-${data.type} ${data.active ? 'active-node' : ''}`;
    el.id = id;
    el.style.transform = `translate(${x}px, ${y}px)`;

    // Header
    const header = document.createElement('div');
    header.className = 'node-header';
    header.innerHTML = `
      <span class="node-title">${data.icon ? data.icon + ' ' : ''}${data.title || data.type}</span>
      <button type="button" class="node-delete-btn" title="Удалить">✕</button>
    `;

    // Sockets container
    const socketsRow = document.createElement('div');
    socketsRow.className = 'node-sockets-row';

    // Inputs
    const inputsCol = document.createElement('div');
    inputsCol.className = 'node-inputs-col';
    (data.inputs || []).forEach(inp => {
      const sock = document.createElement('div');
      sock.className = 'socket-item input-socket-item';
      sock.innerHTML = `
        <div class="socket-pin input-pin" data-socket="${inp.name}" data-node="${id}"></div>
        <span class="socket-label">${inp.label || inp.name}</span>
      `;
      this.bindSocketEvents(sock.querySelector('.socket-pin'), id, inp.name, false);
      inputsCol.appendChild(sock);
    });

    // Outputs
    const outputsCol = document.createElement('div');
    outputsCol.className = 'node-outputs-col';
    (data.outputs || []).forEach(out => {
      const sock = document.createElement('div');
      sock.className = 'socket-item output-socket-item';
      sock.innerHTML = `
        <span class="socket-label">${out.label || out.name}</span>
        <div class="socket-pin output-pin" data-socket="${out.name}" data-node="${id}"></div>
      `;
      this.bindSocketEvents(sock.querySelector('.socket-pin'), id, out.name, true);
      outputsCol.appendChild(sock);
    });

    socketsRow.appendChild(inputsCol);
    socketsRow.appendChild(outputsCol);

    // Body content (controls / sliders / selects)
    const body = document.createElement('div');
    body.className = 'node-body';
    if (data.bodyHtml) {
      body.innerHTML = data.bodyHtml;
    }

    el.appendChild(header);
    el.appendChild(socketsRow);
    if (data.bodyHtml) el.appendChild(body);

    // Dragging setup on header
    header.addEventListener('pointerdown', (e) => {
      if (e.target.classList.contains('node-delete-btn')) return;
      e.stopPropagation();
      this.draggingNode = id;
      this.selectNode(id);

      const rect = this.container.getBoundingClientRect();
      const mouseX = (e.clientX - rect.left - this.panX) / this.zoom;
      const mouseY = (e.clientY - rect.top - this.panY) / this.zoom;

      this.dragOffset = {
        x: mouseX - nodeRecord.x,
        y: mouseY - nodeRecord.y
      };
    });

    // Delete node
    header.querySelector('.node-delete-btn').addEventListener('click', (e) => {
      e.stopPropagation();
      this.removeNode(id);
    });

    // Node click selection
    el.addEventListener('pointerdown', () => {
      this.selectNode(id);
    });

    this.layer.appendChild(el);

    const nodeRecord = {
      id,
      type: data.type,
      title: data.title,
      x,
      y,
      data: data.params || {},
      inputs: data.inputs || [],
      outputs: data.outputs || [],
      el
    };

    this.nodes.set(id, nodeRecord);

    if (data.onInit) {
      data.onInit(nodeRecord, el);
    }

    this.updateWires();
    return nodeRecord;
  }

  selectNode(id) {
    this.selectedNodeId = id;
    this.nodes.forEach((n, nid) => {
      n.el.classList.toggle('selected-node', nid === id);
    });
  }

  setNodeActive(id, isActive) {
    const node = this.nodes.get(id);
    if (node) {
      node.el.classList.toggle('active-node', isActive);
    }
  }

  removeNode(id) {
    const node = this.nodes.get(id);
    if (!node) return;

    // Remove wires attached to this node
    this.wires = this.wires.filter(w => {
      if (w.fromNode === id || w.toNode === id) {
        if (w.pathEl) w.pathEl.remove();
        return false;
      }
      return true;
    });

    node.el.remove();
    this.nodes.delete(id);
    this.evaluate();
  }

  bindSocketEvents(pinEl, nodeId, socketName, isOutput) {
    pinEl.addEventListener('pointerdown', (e) => {
      e.stopPropagation();
      // A finger is captured by the pin it touched; release it so the pin under the finger gets pointerup.
      if (pinEl.hasPointerCapture && pinEl.hasPointerCapture(e.pointerId)) pinEl.releasePointerCapture(e.pointerId);
      if (!isOutput) {
        // If it's an input pin that already has a connection, disconnect it and re-drag
        const existingWireIdx = this.wires.findIndex(w => w.toNode === nodeId && w.toSocket === socketName);
        if (existingWireIdx !== -1) {
          const wire = this.wires[existingWireIdx];
          wire.pathEl.remove();
          this.wires.splice(existingWireIdx, 1);
          this.evaluate();
        }
      }

      const socketPos = this.getSocketPosition(nodeId, socketName, isOutput);
      this.connectingSocket = {
        nodeId,
        socketName,
        isOutput,
        x: socketPos.x,
        y: socketPos.y
      };
    });

    pinEl.addEventListener('pointerup', (e) => {
      e.stopPropagation();
      if (!this.connectingSocket) return;

      // Cannot connect socket to itself or same direction (output to output, input to input)
      if (this.connectingSocket.nodeId === nodeId || this.connectingSocket.isOutput === isOutput) {
        return;
      }

      const fromNode = this.connectingSocket.isOutput ? this.connectingSocket.nodeId : nodeId;
      const fromSocket = this.connectingSocket.isOutput ? this.connectingSocket.socketName : socketName;
      const toNode = this.connectingSocket.isOutput ? nodeId : this.connectingSocket.nodeId;
      const toSocket = this.connectingSocket.isOutput ? socketName : this.connectingSocket.socketName;

      this.connect(fromNode, fromSocket, toNode, toSocket);

      if (this.tempWire) {
        this.tempWire.remove();
        this.tempWire = null;
      }
      this.connectingSocket = null;
    });
  }

  wouldCreateCycle(fromNode, toNode) {
    if (fromNode === toNode) return true;
    const visited = new Set();
    const queue = [toNode];
    while (queue.length > 0) {
      const curr = queue.shift();
      if (curr === fromNode) return true;
      if (!visited.has(curr)) {
        visited.add(curr);
        for (const w of this.wires) {
          if (w.fromNode === curr && !visited.has(w.toNode)) {
            queue.push(w.toNode);
          }
        }
      }
    }
    return false;
  }

  connect(fromNode, fromSocket, toNode, toSocket) {
    // BB-24: Prevent cyclic connections in DAG
    if (this.wouldCreateCycle(fromNode, toNode)) {
      console.warn(`[NodeGraph] Cycle prevented: cannot connect ${fromNode} to ${toNode}`);
      return false;
    }

    // Check if wire already exists
    const exists = this.wires.some(w =>
      w.fromNode === fromNode && w.fromSocket === fromSocket &&
      w.toNode === toNode && w.toSocket === toSocket
    );
    if (exists) return false;

    // Disconnect any existing connection to the same input socket (one wire per input)
    const existingInputIdx = this.wires.findIndex(w => w.toNode === toNode && w.toSocket === toSocket);
    if (existingInputIdx !== -1) {
      this.wires[existingInputIdx].pathEl.remove();
      this.wires.splice(existingInputIdx, 1);
    }

    const wireId = `wire_${Date.now()}_${Math.floor(Math.random() * 1000)}`;
    const pathEl = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    pathEl.setAttribute('class', 'graph-wire');
    pathEl.setAttribute('id', wireId);

    pathEl.addEventListener('click', (e) => {
      e.stopPropagation();
      this.disconnect(wireId);
    });

    this.svg.appendChild(pathEl);

    this.wires.push({
      id: wireId,
      fromNode,
      fromSocket,
      toNode,
      toSocket,
      pathEl
    });

    this.updateWires();
    this.evaluate();
  }

  disconnect(wireId) {
    const idx = this.wires.findIndex(w => w.id === wireId);
    if (idx !== -1) {
      this.wires[idx].pathEl.remove();
      this.wires.splice(idx, 1);
      this.updateWires();
      this.evaluate();
    }
  }

  drawTempWire(x1, y1, x2, y2) {
    if (!this.tempWire) {
      this.tempWire = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      this.tempWire.setAttribute('class', 'graph-wire temp-wire');
      this.svg.appendChild(this.tempWire);
    }
    const d = this.calculateBezierPath(x1, y1, x2, y2);
    this.tempWire.setAttribute('d', d);
  }

  getSocketPosition(nodeId, socketName, isOutput) {
    const node = this.nodes.get(nodeId);
    if (!node) return { x: 0, y: 0 };

    const selector = isOutput ? `.output-pin[data-socket="${socketName}"]` : `.input-pin[data-socket="${socketName}"]`;
    const pin = node.el.querySelector(selector);
    if (!pin) return { x: node.x + 100, y: node.y + 40 };

    const pinRect = pin.getBoundingClientRect();
    const containerRect = this.container.getBoundingClientRect();

    const x = (pinRect.left + pinRect.width / 2 - containerRect.left - this.panX) / this.zoom;
    const y = (pinRect.top + pinRect.height / 2 - containerRect.top - this.panY) / this.zoom;

    return { x, y };
  }

  calculateBezierPath(x1, y1, x2, y2) {
    const dx = Math.abs(x2 - x1);
    const curvature = Math.max(40, dx * 0.45);
    return `M ${x1} ${y1} C ${x1 + curvature} ${y1}, ${x2 - curvature} ${y2}, ${x2} ${y2}`;
  }

  updateWires() {
    this.wires.forEach(wire => {
      const p1 = this.getSocketPosition(wire.fromNode, wire.fromSocket, true);
      const p2 = this.getSocketPosition(wire.toNode, wire.toSocket, false);
      const d = this.calculateBezierPath(p1.x, p1.y, p2.x, p2.y);
      wire.pathEl.setAttribute('d', d);
    });
  }

  evaluate() {
    this.onEvaluation(this.getGraphData());
  }

  getGraphData() {
    const nodesData = [];
    this.nodes.forEach(n => {
      nodesData.push({
        id: n.id,
        type: n.type,
        title: n.title,
        data: n.data,
        x: n.x,
        y: n.y
      });
    });

    return {
      nodes: nodesData,
      wires: this.wires.map(w => ({
        id: w.id,
        fromNode: w.fromNode,
        fromSocket: w.fromSocket,
        toNode: w.toNode,
        toSocket: w.toSocket
      }))
    };
  }

  clear() {
    this.wires.forEach(w => w.pathEl.remove());
    this.wires = [];
    this.nodes.forEach(n => n.el.remove());
    this.nodes.clear();
  }
}

if (typeof window !== 'undefined') {
  window.NodeGraphEngine = NodeGraphEngine;
}
