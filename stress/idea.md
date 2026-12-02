# stress

fix stress testing
make it a jupyter notebook or something idk

stress_download.py
- downloads some graphs

stress_run.py
- just edit different things in the code, no cli
- choose graphs, procs, resolution, rounds

just make an append only results log

benchmark 1, 2, 4, 8 procs
on all reasonable graphs
ideally capture memory usage, load time from file

let's try to get com-friendster running.
probably need to read directly from the .gz file

# four cliques

similar to how triangles can get a special kernel, i wonder if 4 cliques can too

but from triangle testing, it isn't faster to precompute tris, then run pivoter with min_k=3

which is correct: it's not, it isn't?