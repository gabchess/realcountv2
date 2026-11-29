import importGraph from './importGraph';
import readOverview from './overview';

let graph;
self.onmessage = async ({ data }) => {
  try {
    let result;
    if (data.op === 'init') {
      graph = await importGraph((label, progress) => self.postMessage({ progress, label }));
      result = readOverview(graph.db);
    } else if (data.op === 'overview' && graph) result = readOverview(graph.db);
    else throw new Error('This graph action is unavailable.');
    self.postMessage({ id: data.id, result });
  } catch (error) { self.postMessage({ id: data.id, error: error.message }); }
};
