# CONTEXT

Execution end to end of @C:\Users\jean-noel.diltoer\software\sources\modelling-aperta
from osm exportation, network definition to aimsun next importation.

# OUTPUT FOLDER
C:\tmp\riyadh_aimsun_e2e

# ISSUES

- I1: The position of merging link are not considere lane width, which produce overlapping in end points. 
- I2: The link with 'direction' = 2 exist twice in the imported shape, and are generated twice during aimsun importing.
- I3: All link types are imported with the same roadtype.
- I4: Arabic name are wrongly imported.
- I5: nodes attributs are not imported
- I6: Bridges/Tunnels are not exported from OSM
# TARGET
- T1: the last vertex of a link should considere the other links that merge, and be placed with a offset relative to the number of lanes of the other sections.
- T2: if the reverse link exist (also direction=2 + from/to nodes are reverses), the double direction link should be considered as one direction.
- T3: the road_type from OSM should be apply to the corresponding one in aimsun next.
- T4: arabic names should be properly imported.
- T5: nodes attributs such as 'highway' should be imported
- T6: bridges/tunnels levels should be availables in imported model


# MANUAL EDITS 
Several sections and junctions were edited in the .ang under the GKLayer id:`99967`
it can be reexported into gpkg to compare with initial shape, and define pre-importing rules to improve final model.