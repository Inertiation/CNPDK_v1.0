; LayoutChecker.il
; Layer/Purpose, manufacturing-grid and top-level instance checker for IC 6.1.8.
; Scope: shapes in the current edit layout only (no hierarchy traversal).

procedure(LCOnGrid(value grid)
  abs(value - grid * round(value / grid)) < 1.0e-9
)

procedure(LCGeometryP(objType)
  member(objType list("rect" "path" "pathSeg" "polygon"))
)

procedure(LayoutChecker()
  let((cv tf grid total geometryChecked invalidCount offGridCount
       totalInstances uniqueTypes instanceCounts instKey master inst fig
       lpp bbox lowerLeft upperRight)

    cv = geGetEditCellView()

    if(cv then
      if(cv~>viewName == "layout" then
        tf = techGetTechFile(cv)

        if(tf then
          grid = techGetMfgGridResolution(tf)

          if(grid && grid > 0 then
            total = 0
            geometryChecked = 0
            invalidCount = 0
            offGridCount = 0

            printf("\n========================================\n")
            printf(" Layout Checker v0.3\n")
            printf("========================================\n")
            printf("Library : %s\n" cv~>libName)
            printf("Cell    : %s\n" cv~>cellName)
            printf("View    : %s\n" cv~>viewName)
            printf("TechLib : %s\n" tf~>libName)
            printf("Mfg Grid: %.6f um\n\n" grid)

            totalInstances = length(cv~>instances)
            uniqueTypes = 0
            instanceCounts = makeTable('LCInstanceCounts 0)

            foreach(inst cv~>instances
              master = inst~>master
              instKey = sprintf(nil "%s/%s" master~>libName master~>cellName)

              when(instanceCounts[instKey] == 0
                uniqueTypes = uniqueTypes + 1
              )
              instanceCounts[instKey] = instanceCounts[instKey] + 1
            )

            printf("----------- Instance Summary -----------\n")
            printf("Total instances : %d\n" totalInstances)
            printf("Instance types  : %d\n" uniqueTypes)
            foreach(instKey instanceCounts
              printf("%s : %d\n" instKey instanceCounts[instKey])
            )
            printf("----------------------------------------\n\n")

            foreach(fig cv~>shapes
              total = total + 1
              lpp = fig~>lpp

              unless(techGetLP(tf lpp)
                invalidCount = invalidCount + 1
                printf("[Invalid LPP %d] type=%s  lpp=%L  bBox=%L\n"
                       invalidCount fig~>objType lpp fig~>bBox)
              )

              when(LCGeometryP(fig~>objType)
                geometryChecked = geometryChecked + 1
                bbox = fig~>bBox

                when(bbox
                  lowerLeft = car(bbox)
                  upperRight = cadr(bbox)

                  unless(LCOnGrid(car(lowerLeft) grid) &&
                         LCOnGrid(cadr(lowerLeft) grid) &&
                         LCOnGrid(car(upperRight) grid) &&
                         LCOnGrid(cadr(upperRight) grid)
                    offGridCount = offGridCount + 1
                    printf("[Off-grid %d] type=%s  lpp=%L  bBox=%L\n"
                           offGridCount fig~>objType lpp bbox)
                  )
                )
              )
            )

            printf("\n--------------- Summary ----------------\n")
            printf("Total shapes       : %d\n" total)
            printf("Geometry checked   : %d\n" geometryChecked)
            printf("Invalid LPP        : %d\n" invalidCount)
            printf("Off-grid geometry  : %d\n" offGridCount)
            printf("----------------------------------------\n")

            if(invalidCount == 0 && offGridCount == 0 then
              printf("RESULT: PASS\n\n")
            else
              printf("RESULT: CHECK REQUIRED\n\n")
            )
            t
          else
            printf("\nERROR: Invalid manufacturing-grid value.\n")
            nil
          )
        else
          printf("\nERROR: No technology file is attached.\n")
          nil
        )
      else
        printf("\nERROR: The active cellView is not a layout. Click a layout window and run LayoutChecker() again.\n")
        nil
      )
    else
      printf("\nERROR: No active editable cellView.\n")
      nil
    )
  )
)

printf("\nLayoutChecker.il loaded. Run LayoutChecker().\n")
