#!/bin/bash
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
bash scratch/tools/p13d_full_gate.sh > scratch/tools/p13d_gate.run.log 2>&1
echo "wrapper_exit=$?" >> scratch/tools/p13d_gate.run.log
